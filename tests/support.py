import asyncio
import copy
import io
import re
from typing import Any

from enrolhq import EnrolHQClient, NotFoundError, ValidationError
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from mcp import Client
from mcp.server import MCPServer
from mcp.types import CallToolResult

BASE = "https://demo.enrolhq.test/api/v2/"
HOST = "demo.enrolhq.test"
PLAIN_LISTS = {"all-email-tags/"}
BATCH = "batch_update/"
STAGES = "application-status-settings/"
AVAILABILITY = "interview/availabilities/"
STUDENTS = "applications-list/"
ASSIGNED = "interview/assigned-profiles/"
SLOTS = re.compile(r"interview/availabilities/([^/]+)/time-slots/")
OPEN_TIMES = re.compile(r"interview/interviews/([^/]+)/interview_intervals/")
BOOK = re.compile(r"applications/([^/]+)/book_interview/")
CANCEL = re.compile(r"applications/([^/]+)/cancel_interview_booking/")


def matches(row: dict[str, Any], params: dict[str, Any]) -> bool:
    if "interviewer" in params and row.get("interviewer") != params["interviewer"]:
        return False
    if "date_gte" in params and row.get("date", "") < params["date_gte"]:
        return False
    return "date_lt" not in params or row.get("date", "") < params["date_lt"]


def found(row: dict[str, Any], params: dict[str, Any]) -> bool:
    if "id" in params:
        return row.get("id") == params["id"]
    words = (
        f"{row.get('first_name')} {row.get('last_name')} {row.get('parent', '')}".lower().split()
    )
    wanted = str(params.get("search") or "").lower().split()
    return all(any(word.startswith(part) for word in words) for part in wanted)


class Response:
    def __init__(self, payload: Any) -> None:
        self.payload = payload
        self.content = b"" if payload is None else b"x"

    def json(self) -> Any:
        return self.payload


class FakeApi:
    def __init__(self, store: dict[str, Any]) -> None:
        self.store = store
        self.requests: list[tuple[str, str, Any]] = []
        self.refuse: set[str] = set()

    def lookup(self, path: str) -> Any:
        if path in self.store:
            return self.store[path]
        collection, _, record_id = path.rstrip("/").rpartition("/")
        rows = self.store.get(f"{collection}/")
        if isinstance(rows, list):
            for row in rows:
                if str(row.get("id")) == record_id:
                    return row
        raise NotFoundError(404, detail="Not found.")

    def interviews(self, student: str) -> list[dict[str, Any]]:
        for row in self.store[ASSIGNED]:
            if row["id"] == student:
                return row["interviews"]
        self.store[ASSIGNED].append({"id": student, "interviews": []})
        return self.store[ASSIGNED][-1]["interviews"]

    def open_times(self, interview_id: str) -> list[list[dict[str, Any]]]:
        days: dict[str, list[dict[str, Any]]] = {}
        for block in self.store[AVAILABILITY]:
            for slot in self.store["time-slots"].get(block["id"], []):
                days.setdefault(slot["date"], []).append(
                    {
                        "date": slot["date"],
                        "start_time": slot["start_time"],
                        "interviewer": slot["interviewer"],
                        "is_booked": bool(slot["booking"]),
                        "token": None if slot["booking"] else f"{interview_id}|{slot['id']}",
                    }
                )
        return [days[day] for day in sorted(days)]

    def book(self, student: str, token: str) -> dict[str, Any]:
        interview_id, _, slot_id = token.partition("|")
        slots = [slot for rows in self.store["time-slots"].values() for slot in rows]
        slot = next(row for row in slots if row["id"] == slot_id)
        booking = {
            "id": f"b-{slot_id}",
            "date": slot["date"],
            "start_time": slot["start_time"],
            "end_time": slot["end_time"],
            "interviewer": slot["interviewer"],
            "location": {"id": "r1", "name": "Principal's Office"},
        }
        slot["booking"] = booking["id"]
        interview = next(row for row in self.interviews(student) if row["id"] == interview_id)
        interview.update(booking=booking, is_booked=True)
        return booking

    def cancel(self, student: str, booking_id: str) -> None:
        for interview in self.interviews(student):
            if (interview.get("booking") or {}).get("id") == booking_id:
                interview.update(booking=None, is_booked=False)
        for rows in self.store["time-slots"].values():
            for slot in rows:
                if slot["booking"] == booking_id:
                    slot["booking"] = None

    def get(self, url: str, params: Any = None, **kwargs: Any) -> Response:
        path = url.removeprefix(BASE)
        self.requests.append(("GET", path, params))
        if SLOTS.fullmatch(path):
            block = SLOTS.fullmatch(path).group(1)
            return Response(copy.deepcopy(self.store["time-slots"].get(block, [])))
        if OPEN_TIMES.fullmatch(path):
            return Response(self.open_times(OPEN_TIMES.fullmatch(path).group(1)))
        if path in (STUDENTS, ASSIGNED):
            rows = [row for row in self.store[path] if found(row, params or {})]
            return Response(
                {"count": len(rows), "next": None, "previous": None, "results": copy.deepcopy(rows)}
            )
        payload = copy.deepcopy(self.lookup(path))
        if path == AVAILABILITY:
            payload = [row for row in payload if matches(row, params or {})]
        if isinstance(payload, list) and path not in PLAIN_LISTS:
            payload = {"count": len(payload), "next": None, "previous": None, "results": payload}
        return Response(payload)

    def put(self, url: str, json: Any = None, **kwargs: Any) -> Response:
        path = url.removeprefix(BASE)
        body = copy.deepcopy(json)
        if path in self.refuse:
            raise ValidationError(400, detail={"html_template": ["Could not render."]})
        self.requests.append(("PUT", path, body))
        if path == STAGES + BATCH:
            current = {row["id"]: row for row in self.store[STAGES]}
            self.store[STAGES] = [{**current[row["id"]], **row} for row in body]
            return Response(copy.deepcopy(self.store[STAGES]))
        if path.endswith(BATCH):
            rows = [{"id": f"new-{index}", **row} for index, row in enumerate(body, 1)]
            self.store[path.removesuffix(BATCH)] = rows
            return Response(copy.deepcopy(rows))
        if path == "metafields/":
            settings = {k: v for k, v in body.items() if k not in ("block", "field")}
            self.store[path]["field_settings"][body["block"]][body["field"]] = settings
            return Response(settings)
        self.lookup(path).update(body)
        return Response(copy.deepcopy(self.lookup(path)))

    def post(self, url: str, json: Any = None, params: Any = None, **kwargs: Any) -> Response:
        path = url.removeprefix(BASE)
        body = copy.deepcopy(json)
        if path in self.refuse:
            raise ValidationError(400, detail={"html_template": ["Could not render."]})
        self.requests.append(("POST", path, body))
        if path == STUDENTS + "bulk_add_interview/":
            interviews = self.interviews(params["id"])
            if not any(row["interview_type"] == body["interview_type"] for row in interviews):
                interviews.append(interview(f"n-{params['id']}", body["interview_type"]))
            return Response(body)
        if BOOK.fullmatch(path):
            return Response(self.book(BOOK.fullmatch(path).group(1), body["token"]))
        if CANCEL.fullmatch(path):
            self.cancel(CANCEL.fullmatch(path).group(1), body["booking"])
            return Response({})
        rows = self.store.setdefault(path, [])
        row = {"id": f"new-{len(rows) + 1}", **(body or {})}
        rows.append(row)
        return Response(copy.deepcopy(row))

    def delete(self, url: str, **kwargs: Any) -> Response:
        path = url.removeprefix(BASE)
        if path in self.refuse:
            raise ValidationError(400, detail={"detail": "Unable to delete."})
        self.requests.append(("DELETE", path, kwargs.get("json")))
        row = self.lookup(path)
        collection = path.rstrip("/").rpartition("/")[0] + "/"
        self.store[collection].remove(row)
        return Response(None)

    def patch(self, url: str, json: Any = None, **kwargs: Any) -> Response:
        path = url.removeprefix(BASE)
        self.requests.append(("PATCH", path, copy.deepcopy(json)))
        self.lookup(path).update(json)
        return Response(copy.deepcopy(self.lookup(path)))

    def writes(self) -> list[tuple[str, str, Any]]:
        return [request for request in self.requests if request[0] != "GET"]


def make_client(api: FakeApi) -> EnrolHQClient:
    client = EnrolHQClient(base_url=BASE, api_token="test-token")
    for resource in vars(client).values():
        if hasattr(resource, "_base_url"):
            resource._http = api
    return client


def call(server: MCPServer, name: str, arguments: dict[str, Any]) -> CallToolResult:
    async def run() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(run())


def by_field(result: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    return {row["field"]: (row["from"], row["to"]) for row in result["changes"]}


def address(suburb: str) -> dict[str, Any]:
    return {
        "street_address": "1 School Road",
        "suburb": suburb,
        "state": "NSW",
        "postcode": "2073",
        "country": {"id": 36, "name": "Australia", "alpha_2_code": "AU"},
    }


def campus_years(campus: str, available: bool, years: list[int]) -> dict[str, Any]:
    return {
        "id": f"{campus}-years",
        "campus": campus,
        "is_available": available,
        "gender": None,
        "eoi_entry_years": list(years),
        "enr_entry_years": list(years),
        "enq_entry_years": list(years),
        "evt_entry_years": list(years),
    }


def flags(**codes: bool) -> dict[str, bool]:
    return dict(codes)


def template(template_id: str, name: str, kind: str, recipient: str, group: str) -> dict[str, Any]:
    return {
        "id": template_id,
        "name": name,
        "kind": kind,
        "recipient_type": recipient,
        "group": group,
        "subject_template": "{{ school.settings.name }} enquiry",
        "html_template": "<div>Dear {{ profile.parents_salutation }},</div>",
        "from_email": "",
        "staff_recipients": [],
        "staff_reply_to_type": "PRIMARY_CARER" if recipient == "STAFF" else "",
        "attachments": [{"id": "att1", "attachment_file_name": "prospectus.pdf"}],
        "signature": "s1",
        "is_archived": False,
        "is_system": kind == "ENQUIRY_STAFF",
        "is_base_render_needed": True,
        "is_single_email_per_recipient": False,
    }


def stage(code: int, label: str, default: str, **flags: bool) -> dict[str, Any]:
    return {
        "id": f"s{code}",
        "application_status": code,
        "status_label": label,
        "default_status_label": default,
        "is_status_enabled": True,
        "is_status_enabled_editable": True,
        "is_parent_dashboard_stage_visible": False,
        **flags,
    }


def availability(block_id: str, interviewer: str, date: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": block_id,
        "interviewer": interviewer,
        "location": {"id": "r1", "name": "Principal's Office"},
        "date": date,
        "start_time": {"HH": "09", "mm": "00"},
        "end_time": {"HH": "12", "mm": "00"},
        "types": ["y1"],
        "interview_duration_minutes": 30,
        "parents_interview_duration": 25,
        "online_meeting_link": "",
        "meeting_instructions": "",
        "has_bookings": False,
        **extra,
    }


def slot(slot_id: str, date: str, start: str, booking: str | None = None) -> dict[str, Any]:
    hour, minute = start.split(":")
    return {
        "id": slot_id,
        "interviewer": "i1",
        "date": date,
        "start_time": f"{start}:00",
        "end_time": f"{hour}:{int(minute) + 25:02d}:00",
        "booking": booking,
    }


def interview(interview_id: str, kind: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": interview_id,
        "interview_type": kind,
        "interviewer": None,
        "completed_at": None,
        "booking": None,
        "is_booked": False,
        **extra,
    }


def student(student_id: str, first: str, last: str) -> dict[str, Any]:
    return {
        "id": student_id,
        "first_name": first,
        "last_name": last,
        "application_status": 9,
        "entry_grade": 7,
        "entry_year": 2027,
    }


def tiny_font() -> bytes:
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder([".notdef", "A"])
    builder.setupCharacterMap({65: "A"})
    pen = TTGlyphPen(None)
    pen.moveTo((0, 0))
    pen.lineTo((500, 0))
    pen.lineTo((250, 700))
    pen.closePath()
    builder.setupGlyf({".notdef": TTGlyphPen(None).glyph(), "A": pen.glyph()})
    builder.setupHorizontalMetrics({".notdef": (500, 0), "A": (500, 0)})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": "Check", "styleName": "Regular"})
    builder.setupOS2()
    builder.setupPost()
    output = io.BytesIO()
    builder.save(output)
    return output.getvalue()


def school_store() -> dict[str, Any]:
    return {
        "school/": {
            "name": "Example Grammar",
            "business_number_abbreviation": "ABN",
            "school": {
                "tzname": "Australia/Sydney",
                "cors": [],
                "country": {"id": 36, "name": "Australia", "alpha_2_code": "AU"},
            },
            "attendance_types": [{"id": "a1", "name": "Day"}],
        },
        "school-campuses/": [
            {
                "id": "c1",
                "name": "Senior Campus",
                "is_default": True,
                "telephone": "+61290000000",
                "email": "enrol@example.edu.au",
                "registrar_name": "Sam Lee",
                "residential_address": address("Pymble"),
                "cms_images": {"logo_dark": "https://cdn.test/logo.png", "favicon": None},
            },
            {
                "id": "c2",
                "name": "Junior Campus",
                "is_default": False,
                "telephone": "+61291111111",
                "email": "junior@example.edu.au",
                "registrar_name": "Kim Tan",
                "residential_address": address("Turramurra"),
                "cms_images": {},
            },
        ],
        "cms-look-and-feel/": {
            "palette": {"primary_color": "#112233", "secondary_color": "#445566"},
            "form_header_themes": {
                "lead": "dark",
                "enq": "dark",
                "evt": "dark",
                "eoi": "dark",
                "enr": "dark",
                "cust": "dark",
            },
            "fonts": {"light": None, "regular": "f1", "medium": None, "bold": None, "brand": None},
            "font_library": [
                {"id": "f1", "name": "DINOT Regular"},
                {"id": "f2", "name": "Playfair Display"},
            ],
        },
        "extra-frontend-code/": {
            "page_head_html": "<style>\n/* brand */\n.btn { border-radius: 0; }\n</style>\n"
            '<script async src="https://www.googletagmanager.com/gtag/js?id=G-OLD"></script>'
        },
        "cms-settings/": {
            "school_level_label": "Year",
            "enquiry": {"page_header": "Enquire", "intro": "<p>" + "welcome " * 40 + "</p>"},
            "event_booking": {"make_booking_button_label": "Book"},
            "school_policy_agreement_items": [{"id": "p1"}],
        },
        "entry-grade-settings/": {
            "first_grade_age": 5,
            "is_entry_year_disabled": False,
            "entry_grade_settings": [
                {
                    "entry_grade": 7,
                    "label": "",
                    "default_label": "Year 7",
                    "campus_entry_years_settings": [
                        campus_years("c1", True, [2027]),
                        campus_years("c2", False, []),
                    ],
                },
                {
                    "entry_grade": 8,
                    "label": "Form 2",
                    "default_label": "Year 8",
                    "campus_entry_years_settings": [
                        campus_years("c1", False, []),
                        campus_years("c2", False, []),
                    ],
                },
            ],
        },
        "metafields/": {
            "field_settings": {
                "parent": {
                    "_meta": {"permanent": ["first_name"]},
                    "first_name": {
                        "label": "first name",
                        "enabled": flags(enq=True, cust=True, admin=True),
                        "mandatory": flags(enq=True, cust=True),
                    },
                    "title": {
                        "label": "title",
                        "enabled": flags(enq=True, cust=True, admin=True),
                        "mandatory": flags(enq=False, cust=False),
                    },
                    "how_hear": {
                        "label": "how did you hear about us",
                        "enabled": flags(enq=True, cust=True, admin=True),
                        "mandatory": flags(enq=False, cust=False),
                        "options": ["Website", "Friend"],
                        "disabled_options": [],
                    },
                }
            },
            "default_field_settings": {},
        },
        "event-settings/": {
            "event_kind_options": [
                {"id": "k1", "label": "Open Day", "slug": "open-day", "is_enabled": True}
            ],
            "event_reminder_hours": 24,
            "event_booking_availability_policy": "UNTIL_SESSION_START",
        },
        "staff-events/": [],
        "application-status-settings/": [
            stage(0, "", "Enquiry - Online", is_status_enabled_editable=False),
            stage(9, "Waiting Pool", "Wait List", is_parent_dashboard_stage_visible=True),
            stage(5, "", "Community", is_status_enabled=False),
        ],
        "interview/settings/": {
            "interview_duration_minutes": 30,
            "parents_interview_duration": 25,
            "interview_categories": [],
            "interview_types": [
                {"id": "y1", "name": "Interview", "is_removable": False},
                {"id": "y2", "name": "Scholarship interview", "is_removable": True},
            ],
            "is_interview_booking_enabled": True,
            "booking_allowed_statuses": [9],
            "is_interview_cancelling_enabled": True,
            "interview_cancel_threshold_days": 0,
            "allow_to_book_starting_from_x_days_before": None,
            "allow_to_book_up_to_x_days_before": 5,
            "max_active_intervals_per_day": 4,
            "max_intervals_days": 8,
            "parent_interview_reminder_hours": 48,
            "staff_interview_reminder_hours": 48,
            "interview_questions_attachment_src": None,
            "is_ical_add_cancelled_prefix": False,
            "is_ical_delete_cancelled_events": False,
        },
        "school-locations/": [
            {
                "id": "r1",
                "name": "Principal's Office",
                "hint_text": "Level 1, Admin Building",
                "hint_image": None,
                "campus": "c1",
            }
        ],
        "interview/interviewers/": [
            {
                "id": "i1",
                "name": "Kim Tan",
                "email": "kim@example.edu.au",
                "default_location": {"id": "r1", "name": "Principal's Office"},
                "calendar": "https://demo.enrolhq.test/ical/abc",
                "is_hide_interviewer_name": False,
                "is_interview_booking_enabled": True,
            },
            {
                "id": "i2",
                "name": "Sam Lee",
                "email": "sam@example.edu.au",
                "default_location": None,
                "calendar": "https://demo.enrolhq.test/ical/def",
                "is_hide_interviewer_name": True,
                "is_interview_booking_enabled": False,
            },
        ],
        "interview/availabilities/": [
            availability("v1", "i1", "2099-03-02"),
            availability("v2", "i1", "2099-03-03", has_bookings=True),
            availability("v3", "i2", "2099-03-02"),
            availability("v0", "i1", "2001-01-01"),
        ],
        "time-slots": {
            "v1": [slot("k1", "2099-03-02", "09:00"), slot("k2", "2099-03-02", "09:30")],
            "v2": [slot("k3", "2099-03-03", "09:00", "b2"), slot("k4", "2099-03-03", "09:30")],
        },
        "applications-list/": [
            student("p1", "Ava", "Chen"),
            student("p2", "Ben", "Ortiz"),
            student("p3", "Ava", "Chandra"),
            {**student("p4", "Tom", "Jones"), "parent": "Sarah Jones"},
        ],
        "interview/assigned-profiles/": [
            {
                "id": "p2",
                "interviews": [
                    interview(
                        "n2",
                        "y1",
                        is_booked=True,
                        booking={
                            "id": "b2",
                            "date": "2099-03-03",
                            "start_time": "09:00:00",
                            "end_time": "09:25:00",
                            "interviewer": "i1",
                            "location": {"id": "r1", "name": "Principal's Office"},
                        },
                    )
                ],
            }
        ],
        "interview/questions/sections/": [
            {
                "id": "q1",
                "position": 1,
                "label": "Interview Comments",
                "allowed_entry_grades": [],
                "allowed_campuses": [],
                "allowed_attendance_types": ["a1"],
                "allowed_custom_categories_options": [],
                "questions": [
                    {
                        "id": "qa",
                        "position": 1,
                        "label": "1. Academic",
                        "lines_for_answer": 4,
                        "is_underline_shown": True,
                    },
                    {
                        "id": "qb",
                        "position": 2,
                        "label": "2. Family",
                        "lines_for_answer": 4,
                        "is_underline_shown": True,
                    },
                ],
            },
            {
                "id": "q2",
                "position": 2,
                "label": "Boarding",
                "allowed_entry_grades": [7],
                "allowed_campuses": ["c1"],
                "allowed_attendance_types": [],
                "allowed_custom_categories_options": [],
                "questions": [
                    {
                        "id": "qc",
                        "position": 1,
                        "label": "Readiness",
                        "lines_for_answer": 2,
                        "is_underline_shown": False,
                    }
                ],
            },
        ],
        "interview/pdf-settings/": {
            "pdf_settings": {
                "title": "Interview Review",
                "is_avatar_visible": True,
                "is_medical_data_visible": True,
                "is_uploaded_documents_visible": False,
                "is_interview_questions_page_break_enabled": True,
            },
            "default_pdf_settings": {"title": "Interview Review"},
        },
        "forms/staff/": [
            {
                "id": "f-custom",
                "title": "Media Consent",
                "form_slug": "media-consent",
                "kind": "CUSTOM",
                "is_active": False,
            },
            {
                "id": "f-enq",
                "title": "Enquiry",
                "form_slug": "enquiry",
                "kind": "ENQUIRY",
                "is_active": True,
            },
        ],
        "email-template-groups/": [
            {"id": "g-enq", "name": "Enquiry", "is_system": True},
            {"id": "g-mkt", "name": "Marketing", "is_system": True},
        ],
        "email-signatures/": [
            {"id": "s1", "name": "Registrar", "html_template": "<div>Sam Lee</div>"}
        ],
        "email-templates/": [
            template("t1", "Enquiry Parent", "ENQUIRY_PARENT", "PRIMARY_CARER", "g-enq"),
            template("t2", "Enquiry Parent", "ENQUIRY_PARENT", "SECONDARY_CARERS", "g-enq"),
            template("t3", "Enquiry Staff", "ENQUIRY_STAFF", "STAFF", "g-enq"),
            template("t4", "Tour reminder", "CUSTOM", "CARERS", "g-mkt"),
        ],
        "all-email-tags/": [
            {
                "kind": "PROFILE",
                "label": "First name",
                "description": "",
                "example_result": "Sam",
                "tag": "{{ profile.first_name }}",
            },
            {
                "kind": "SCHOOL",
                "label": "School name",
                "description": "As set in school details",
                "example_result": "",
                "tag": "{{ school.settings.name }}",
            },
        ],
        "followup-groups/": [{"id": "ag1", "name": "Reminders"}],
        "followups/": [
            {
                "id": "a1",
                "name": "Tour reminder",
                "group": "ag1",
                "email_templates": ["t4"],
                "carer_sms_templates": ["sms1"],
                "target_application_status": None,
                "identity_lock_action": "",
                "custom_categories_options": [],
                "trigger": {
                    "id": "tr1",
                    "delay_hours": 48,
                    "trigger_event_codes": [
                        "EVENT_BOOKING_REMINDER:k1",
                        "EVENT_BOOKING_REMINDER:gone",
                    ],
                    "cancel_event_codes": [],
                    "is_active": True,
                },
                "exclude_application_statuses": [],
                "allowed_application_statuses": [9],
                "allowed_entry_grades": [7],
                "allowed_entry_years": [2027],
                "allowed_custom_categories_options": [],
                "allowed_attendance_types": [],
                "allowed_campuses": ["c1"],
            }
        ],
        "followups/system_event_codes/": {
            "choices": [
                ["ENQUIRY_FORM_SUBMITTED", "Enquiry Form Submitted"],
                ["EOI_SUBMITTED", "Expression of Interest Submitted/Paid"],
                ["EVENT_BOOKING_REMINDER", "Event Booking Reminder (for Carer)"],
                ["EVENT_REMINDER", "Event Reminder (for Staff)"],
                ["CUSTOM_FORM_COMPLETED", "Custom Form Submitted"],
                ["LEAD_SUBMITTED", "Lead Submitted"],
            ],
            "staff": ["EVENT_REMINDER"],
            "complex": [
                "CUSTOM_FORM_COMPLETED",
                "EVENT_BOOKING_REMINDER",
                "EVENT_REMINDER",
                "LEAD_SUBMITTED",
            ],
            "custom_form": ["CUSTOM_FORM_COMPLETED"],
            "event_booking": ["EVENT_BOOKING_REMINDER", "EVENT_REMINDER"],
            "lead": ["LEAD_SUBMITTED"],
            "reminder_hours_map": {"EVENT_BOOKING_REMINDER": 168, "EVENT_REMINDER": 168},
        },
        "forms/staff/f-custom/": {
            "id": "f-custom",
            "title": "Media Consent",
            "form_slug": "media-consent",
            "is_active": False,
            "is_private": False,
            "allowed_application_statuses": [9],
            "allowed_entry_grades": [],
            "allowed_entry_years": [2027],
            "allowed_campuses": [],
            "campus_cms_settings": [
                {
                    "id": "page1",
                    "campus": "c1",
                    "introductory_html": "",
                    "after_submit_settings": {
                        "action": "SHOW_CONFIRMATION",
                        "confirmation_html": "<p>Thanks.</p>",
                    },
                }
            ],
            "schema": {
                "schema_data": [
                    {
                        "title": "Consent",
                        "name": "consent",
                        "elements": [
                            {
                                "element_type": "RADIO",
                                "name": "photo_ok",
                                "label": "Photos may be published",
                                "description": "",
                                "is_required": True,
                                "options": ["Yes", "No"],
                                "is_enabled": True,
                                "css_class": "",
                                "css_style": "",
                            }
                        ],
                    }
                ],
                "local_fields_settings": {},
                "is_published": True,
            },
        },
    }
