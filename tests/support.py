import asyncio
import copy
from typing import Any

from enrolhq import EnrolHQClient, NotFoundError, ValidationError
from mcp import Client
from mcp.server import MCPServer
from mcp.types import CallToolResult

BASE = "https://demo.enrolhq.test/api/v2/"
HOST = "demo.enrolhq.test"
PLAIN_LISTS = {"all-email-tags/"}
BATCH = "batch_update/"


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

    def get(self, url: str, params: Any = None, **kwargs: Any) -> Response:
        path = url.removeprefix(BASE)
        self.requests.append(("GET", path, params))
        payload = copy.deepcopy(self.lookup(path))
        if isinstance(payload, list) and path not in PLAIN_LISTS:
            payload = {"count": len(payload), "next": None, "previous": None, "results": payload}
        return Response(payload)

    def put(self, url: str, json: Any = None, **kwargs: Any) -> Response:
        path = url.removeprefix(BASE)
        body = copy.deepcopy(json)
        if path in self.refuse:
            raise ValidationError(400, detail={"html_template": ["Could not render."]})
        self.requests.append(("PUT", path, body))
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
        rows = self.store.setdefault(path, [])
        row = {"id": f"new-{len(rows) + 1}", **(body or {})}
        rows.append(row)
        return Response(copy.deepcopy(row))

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
            {
                "application_status": 0,
                "status_label": "",
                "default_status_label": "Enquiry - Online",
                "is_status_enabled": True,
            },
            {
                "application_status": 9,
                "status_label": "Waiting Pool",
                "default_status_label": "Wait List",
                "is_status_enabled": True,
            },
            {
                "application_status": 5,
                "status_label": "",
                "default_status_label": "Community",
                "is_status_enabled": False,
            },
        ],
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
