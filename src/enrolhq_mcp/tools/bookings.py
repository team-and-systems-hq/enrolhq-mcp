import datetime as dt
from collections.abc import Callable
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api import UUID, App, choices
from ..changes import APPLY, change, finish
from .interviews import BY_DATE, clock, find_interviewer
from .names import Names, same
from .read import managed_in_enrolhq

MATCH_LIMIT = 10
BLOCK_LIMIT = 150
SLOT_LIMIT = 80
TRASHED = 7
ASSIGNED = "INTERVIEW_ASSIGNED"
CANCELLED = "INTERVIEW_BOOKING_CANCELLED_BY_STAFF"
REMINDERS = ("PARENT_INTERVIEW_REMINDER", "STAFF_INTERVIEW_REMINDER")
QUIET_BOOKING = (
    "Booking as staff sends the family nothing by itself. They hear about it from a "
    "reminder automation, or from a staff member."
)
MORE_TIMES = "More times may be free after these. Pass from_date to look further ahead."
NOT_RUN = (
    "EnrolHQ drops a delayed Interview Assigned automation once the interview is booked, "
    "so these do not run."
)


def school_now(app: App) -> dt.datetime:
    region = app.client.school.get().get("school") or {}
    try:
        zone = ZoneInfo(str(region.get("tzname") or ""))
    except (KeyError, ValueError, OSError):
        return dt.datetime.now()
    return dt.datetime.now(zone).replace(tzinfo=None)


def full_name(row: dict[str, Any]) -> str:
    return f"{row.get('first_name') or ''} {row.get('last_name') or ''}".strip()


def student_view(names: Names, row: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": full_name(row),
        "stage": names.statuses.get(row.get("application_status")),
        "year_level": names.grades.get(row.get("entry_grade"), row.get("entry_grade")),
        "entry_year": row.get("entry_year"),
    }


def own_name(row: dict[str, Any], text: str) -> bool:
    parts = (row.get("first_name"), row.get("preferred_name"), row.get("last_name"))
    words = " ".join(str(part or "") for part in parts).lower().split()
    return all(any(word.startswith(part) for word in words) for part in text.lower().split())


def listed(names: Names, rows: list[dict[str, Any]]) -> str:
    return "; ".join(
        f"{view['name']} ({view['year_level']}, {view['entry_year']}, {view['stage']}, "
        f"id {row.get('id')})"
        for row in rows[:MATCH_LIMIT]
        for view in [student_view(names, row)]
    )


def find_student(app: App, names: Names, student: str) -> dict[str, Any]:
    text = student.strip()
    if not text:
        raise ToolError("Name the student.")
    by_id = bool(UUID.match(text))
    filters = {"id": text} if by_id else {"search": text}
    found = []
    for row in app.client.applications.list(page_size=MATCH_LIMIT + 1, **filters):
        found.append(row)
        if len(found) > MATCH_LIMIT:
            break
    rows = [row for row in found if row.get("application_status") != TRASHED]
    if found and not rows:
        raise ToolError(
            f"{full_name(found[0])} is in the trash, and EnrolHQ does not book interviews for "
            "a trashed student. Restore the student in EnrolHQ first."
        )
    if not rows:
        raise ToolError(f"No student matches {student!r}.")
    if by_id:
        return rows[0]
    exact = [row for row in rows if same(full_name(row), text)]
    if len(exact) == 1:
        return exact[0]
    if len(rows) == 1 and own_name(rows[0], text):
        return rows[0]
    if len(rows) == 1:
        raise ToolError(
            f"No student is called {student!r}. The search found {listed(names, rows)}, "
            "perhaps through a parent's name or contact details. Ask the person whether "
            "that is the student, then pass that student's id."
        )
    raise ToolError(
        f"More than one student matches {student!r}: {listed(names, rows)}. Ask the person "
        "which one, then pass that student's id."
    )


def booking_view(names: Names, booking: dict[str, Any] | None) -> dict[str, Any] | None:
    if not booking:
        return None
    return {
        "date": booking.get("date"),
        "start": clock(booking.get("start_time")),
        "end": clock(booking.get("end_time")),
        "interviewer": names.interviewers.get(booking.get("interviewer")),
        "location": (booking.get("location") or {}).get("name"),
    }


def booking_text(names: Names, booking: dict[str, Any] | None) -> str | None:
    view = booking_view(names, booking)
    if view is None:
        return None
    return (
        f"{view['date']} {view['start']}-{view['end']} with {view['interviewer']} "
        f"at {view['location']}"
    )


def current_booking(interview: dict[str, Any]) -> dict[str, Any] | None:
    return interview.get("booking") if interview.get("is_booked") else None


def interview_view(names: Names, interview: dict[str, Any]) -> dict[str, Any]:
    return {
        "interview_type": names.interview_types.get(interview.get("interview_type")),
        "interviewer": names.interviewers.get(interview.get("interviewer")),
        "completed": bool(interview.get("completed_at")),
        "booking": booking_view(names, current_booking(interview)),
    }


def free_slots(
    app: App,
    names: Names,
    kind: Any,
    interviewer: Any,
    first_day: dt.date,
    last_day: dt.date | None,
    now: dt.datetime,
    limit: int | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    filters: dict[str, Any] = {"ordering": BY_DATE, "date_gte": first_day.isoformat()}
    if last_day is not None:
        filters["date_lt"] = (last_day + dt.timedelta(days=1)).isoformat()
    if interviewer is not None:
        filters["interviewer"] = interviewer
    slots: list[dict[str, Any]] = []
    blocks = 0
    for block in app.client.interviews.availabilities(page_size=100, **filters):
        if kind not in (block.get("types") or []):
            continue
        if blocks == BLOCK_LIMIT or (limit is not None and len(slots) >= limit):
            return slots, True
        blocks += 1
        length = block.get("parents_interview_duration") or 0
        for slot in app.client.interviews.time_slots(block["id"]):
            day = dt.date.fromisoformat(str(slot.get("date")))
            start = dt.datetime.combine(day, dt.time.fromisoformat(str(slot.get("start_time"))))
            if slot.get("booking") or start <= now:
                continue
            slots.append(
                {
                    "date": slot.get("date"),
                    "start": clock(slot.get("start_time")),
                    "end": (start + dt.timedelta(minutes=length)).strftime("%H:%M"),
                    "interviewer": names.interviewers.get(slot.get("interviewer")),
                    "interviewer_id": slot.get("interviewer"),
                    "location": (block.get("location") or {}).get("name"),
                }
            )
    return slots, False


def in_order(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(slots, key=lambda slot: (slot["date"], slot["start"], str(slot["interviewer"])))


def shown(slot: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in slot.items() if key != "interviewer_id"}


def started_by(
    names: Names, automations: list[dict[str, Any]], event: str, kind: Any
) -> list[dict[str, Any]]:
    rows = []
    for row in automations:
        trigger = row.get("trigger") or {}
        if not trigger.get("is_active"):
            continue
        if f"{event}:{kind}" not in (trigger.get("trigger_event_codes") or []):
            continue
        view: dict[str, Any] = {
            "automation": row.get("name"),
            "when": names.events.get(event, event),
            "delay_hours": trigger.get("delay_hours") or 0,
            "email_templates": sorted(
                {
                    str(names.template_names.get(template, template))
                    for template in row.get("email_templates") or []
                }
            ),
        }
        if row.get("target_application_status") is not None:
            view["set_status"] = names.statuses.get(row.get("target_application_status"))
        rows.append({**view, **managed_in_enrolhq(row)})
    return rows


def open_interviews(app: App, student_id: Any) -> list[dict[str, Any]]:
    rows = app.client.interviews.student_interviews(student_id)
    return [row for row in rows if not row.get("completed_at")]


def wanted_day(date: str) -> dt.date:
    try:
        return dt.date.fromisoformat(date.strip())
    except ValueError:
        raise ToolError(f"{date!r} is not a date. Write dates as 2027-03-02.") from None


def get_student_interviews(app: App, student: str, from_date: str | None) -> dict[str, Any]:
    names = Names(app)
    row = find_student(app, names, student)
    interviews = app.client.interviews.student_interviews(row["id"])
    now = school_now(app)
    first_day = max(wanted_day(from_date), now.date()) if from_date else now.date()
    views = []
    for interview in interviews:
        view = interview_view(names, interview)
        if not view["completed"] and view["booking"] is None:
            slots, more = free_slots(
                app,
                names,
                interview.get("interview_type"),
                interview.get("interviewer"),
                first_day,
                None,
                now,
                SLOT_LIMIT,
            )
            view["open_times"] = [shown(slot) for slot in in_order(slots)[:SLOT_LIMIT]]
            if more or len(slots) > SLOT_LIMIT:
                view["open_times_note"] = MORE_TIMES
        views.append(view)
    result: dict[str, Any] = {
        "school": app.host,
        "student": student_view(names, row),
        "interviews": views,
    }
    if not views:
        result["note"] = (
            "This student has no interview yet. enrolhq_book_interview gives them one and "
            "books it. Upcoming availability is in the interview_availability area."
        )
    return result


def pick_type(names: Names, interviews: list[dict[str, Any]], interview_type: str | None) -> Any:
    if interview_type is not None:
        return names.id_for(names.interview_types, interview_type, "interview type")
    if len(names.interview_types) == 1:
        return next(iter(names.interview_types))
    if len(interviews) == 1:
        return interviews[0].get("interview_type")
    raise ToolError(f"Name the interview type. Types: {choices(names.interview_types.values())}.")


def book_interview(
    app: App,
    student: str,
    date: str,
    start_time: str,
    interview_type: str | None,
    interviewer: str | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    names = Names(app)
    row = find_student(app, names, student)
    interviews = open_interviews(app, row["id"])
    kind = pick_type(names, interviews, interview_type)
    label = names.interview_types.get(kind)
    current = next((item for item in interviews if item.get("interview_type") == kind), None)
    assigned = current.get("interviewer") if current else None
    person = assigned
    if interviewer is not None:
        person = find_interviewer(names, interviewer)["id"]
        if assigned is not None and person != assigned:
            raise ToolError(
                f"This {label} interview is assigned to {names.interviewers.get(assigned)}, so "
                "only their times can be booked. Transfer it to another interviewer in "
                "EnrolHQ first."
            )
    day = wanted_day(date)
    wanted = clock(start_time)
    now = school_now(app)
    if dt.datetime.combine(day, dt.time.fromisoformat(wanted)) <= now:
        raise ToolError(
            f"{day.isoformat()} {wanted} has already passed at the school, where it is "
            f"{now:%Y-%m-%d %H:%M}."
        )
    held = current_booking(current) if current else None
    on_day = in_order(free_slots(app, names, kind, person, day, day, now)[0])
    matches = [slot for slot in on_day if slot["start"] == wanted]
    same_slot = (
        held is not None
        and held.get("date") == day.isoformat()
        and clock(held.get("start_time")) == wanted
        and (person is None or held.get("interviewer") == person)
    )
    if same_slot:
        matches = []
    elif not matches:
        free = ", ".join(sorted({f"{slot['start']} ({slot['interviewer']})" for slot in on_day}))
        raise ToolError(
            f"No free {label} time at {wanted} on {day.isoformat()}. "
            + (f"Free that day: {free}." if free else "Nothing is free that day.")
        )
    if len({slot["interviewer_id"] for slot in matches}) > 1:
        raise ToolError(
            f"More than one interviewer is free at {wanted}: "
            f"{choices(slot['interviewer'] for slot in matches)}. Name the interviewer."
        )
    slot = matches[0] if matches else None
    changes: list[dict[str, Any]] = []
    steps: list[Callable[[], Any]] = []
    now_events: tuple[str, ...] = ()
    if slot is not None:
        if current is None:
            changes += change("interview", None, label)
            steps.append(lambda: client.interviews.assign(row["id"], kind))
            now_events += (ASSIGNED,)
        if held is not None:
            steps.append(lambda: client.interviews.cancel_booking(row["id"], held["id"]))
            now_events += (CANCELLED,)
        target = f"{slot['date']} {slot['start']}-{slot['end']} with {slot['interviewer']} at {slot['location']}"
        changes += change("booking", booking_text(names, held), target)

        def book() -> Any:
            interview = next(
                (
                    item
                    for item in open_interviews(app, row["id"])
                    if item.get("interview_type") == kind
                ),
                None,
            )
            if interview is None:
                raise ToolError("EnrolHQ did not give the student an interview to book.")
            token = next(
                (
                    time["token"]
                    for time in client.interviews.open_times(interview["id"])
                    if not time.get("is_booked")
                    and time.get("date") == slot["date"]
                    and clock(time.get("start_time")) == slot["start"]
                    and time.get("interviewer") == slot["interviewer_id"]
                ),
                None,
            )
            if token is None:
                raise ToolError("That time was taken a moment ago.")
            return client.interviews.book(row["id"], token)

        steps.append(book)
    extra: dict[str, Any] = {
        "student": student_view(names, row),
        "interview_type": label,
        "family_told": QUIET_BOOKING,
    }
    automations = list(client.automations.list(page_size=1000))
    assigned = started_by(names, automations, ASSIGNED, kind) if ASSIGNED in now_events else []
    dropped = [item for item in assigned if item["delay_hours"]]
    starts = [item for item in assigned if not item["delay_hours"]]
    if CANCELLED in now_events:
        starts += started_by(names, automations, CANCELLED, kind)
    if starts:
        extra["automations_this_starts"] = starts
    if dropped:
        extra["automations_not_run"] = {
            "automations": [item["automation"] for item in dropped],
            "why": NOT_RUN,
        }
    later = [item for event in REMINDERS for item in started_by(names, automations, event, kind)]
    if later:
        extra["reminder_automations"] = later
    if held is not None and slot is not None:
        extra["moved"] = (
            "EnrolHQ cannot move a booking, so the current one is cancelled and a new one "
            "is made. The cancellation counts as cancelled by staff."
        )
    return finish(
        app,
        tool="enrolhq_book_interview",
        changes=changes,
        apply=apply,
        snapshot={"student": row.get("id"), "interviews": interviews},
        extra=extra,
        write=steps,
    )


def cancel_interview_booking(
    app: App, student: str, interview_type: str | None, apply: bool
) -> dict[str, Any]:
    client = app.client
    names = Names(app)
    row = find_student(app, names, student)
    booked = [item for item in open_interviews(app, row["id"]) if current_booking(item)]
    if interview_type is not None:
        kind = names.id_for(names.interview_types, interview_type, "interview type")
        booked = [item for item in booked if item.get("interview_type") == kind]
    if not booked:
        raise ToolError(f"{full_name(row)} has no interview booked.")
    if len(booked) > 1:
        raise ToolError(
            "More than one interview is booked. Name the interview type: "
            f"{choices(names.interview_types.get(item.get('interview_type')) for item in booked)}."
        )
    interview = booked[0]
    held = interview["booking"]
    extra: dict[str, Any] = {
        "student": student_view(names, row),
        "interview_type": names.interview_types.get(interview.get("interview_type")),
    }
    automations = list(client.automations.list(page_size=1000))
    starts = started_by(names, automations, CANCELLED, interview.get("interview_type"))
    if starts:
        extra["automations_this_starts"] = starts
    return finish(
        app,
        tool="enrolhq_cancel_interview_booking",
        changes=change("booking", booking_text(names, held), None),
        apply=apply,
        snapshot={"student": row.get("id"), "interview": interview},
        extra=extra,
        write=lambda: client.interviews.cancel_booking(row["id"], held["id"]),
    )


def register(add: Callable[..., None], app: App) -> None:
    def enrolhq_get_student_interviews(
        student: Annotated[
            str,
            Field(description="The student's full name, or their id when a name matches several."),
        ],
        from_date: Annotated[
            str | None,
            Field(description="Show free times from this date, written as 2027-03-02."),
        ] = None,
    ) -> dict[str, Any]:
        return get_student_interviews(app, student, from_date)

    def enrolhq_book_interview(
        student: Annotated[
            str,
            Field(description="The student's full name, or their id when a name matches several."),
        ],
        date: Annotated[str, Field(description="The date, written as 2027-03-02.")],
        start_time: Annotated[
            str, Field(description="The start of a free time on that date, such as 09:30.")
        ],
        interview_type: Annotated[
            str | None,
            Field(description="The interview type. Needed when the school has more than one."),
        ] = None,
        interviewer: Annotated[
            str | None,
            Field(description="The interviewer. Needed when more than one is free at that time."),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return book_interview(app, student, date, start_time, interview_type, interviewer, apply)

    def enrolhq_cancel_interview_booking(
        student: Annotated[
            str,
            Field(description="The student's full name, or their id when a name matches several."),
        ],
        interview_type: Annotated[
            str | None,
            Field(description="The interview type, when the student has more than one booked."),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return cancel_interview_booking(app, student, interview_type, apply)

    add(enrolhq_get_student_interviews, read_only=True)
    add(enrolhq_book_interview, read_only=False)
    add(enrolhq_cancel_interview_booking, read_only=False)
