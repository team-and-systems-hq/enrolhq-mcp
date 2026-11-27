import datetime as dt
from collections.abc import Callable
from typing import Annotated, Any, Literal

from enrolhq import json_time
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api import App, choices, find_campus
from ..changes import APPLY, created, diff, finish
from .names import Names, same

AVAILABILITY_LIMIT = 200
DATES_LIMIT = 62
NO_LIMIT = "no limit"
BY_DATE = "date,start_time,created_at"
SETTING_KEYS = {
    "interview_minutes": "interview_duration_minutes",
    "parent_minutes": "parents_interview_duration",
    "parents_can_book": "is_interview_booking_enabled",
    "parents_can_cancel": "is_interview_cancelling_enabled",
    "cancel_days_before": "interview_cancel_threshold_days",
    "book_from_days_before": "allow_to_book_starting_from_x_days_before",
    "book_until_days_before": "allow_to_book_up_to_x_days_before",
    "slots_offered_per_day": "max_active_intervals_per_day",
    "days_offered": "max_intervals_days",
    "parent_reminder_hours": "parent_interview_reminder_hours",
    "staff_reminder_hours": "staff_interview_reminder_hours",
}
REMINDERS = ("parent_reminder_hours", "staff_reminder_hours")
REMINDER_NOTE = (
    "An interview reminder automation fires this many hours before the interview, plus "
    "the automation's own delay. Check the reminder automations still read correctly."
)
BOOKABLE_NOTE = (
    "Parents who are allowed to book an interview can pick these times as soon as they are saved."
)


def clock(value: Any) -> str:
    time = json_time(value) or {}
    return f"{time.get('HH', '00')}:{time.get('mm', '00')}"


def minutes(value: Any) -> int:
    time = json_time(value) or {}
    return int(time.get("HH", 0)) * 60 + int(time.get("mm", 0))


def settings_view(names: Names, settings: dict[str, Any]) -> dict[str, Any]:
    view: dict[str, Any] = {name: settings.get(key) for name, key in SETTING_KEYS.items()}
    view["interview_types"] = sorted(
        str(row.get("name")) for row in settings.get("interview_types") or []
    )
    view["booking_statuses"] = [
        names.statuses.get(status, status)
        for status in settings.get("booking_allowed_statuses") or []
    ]
    return view


def interview_settings(app: App) -> dict[str, Any]:
    names = Names(app)
    settings = names.interview_settings
    return {
        **settings_view(names, settings),
        "interview_types": [
            {
                "name": row.get("name"),
                "id": row.get("id"),
                "in_use": not row.get("is_removable", True),
            }
            for row in settings.get("interview_types") or []
        ],
        "questions_document_uploaded": bool(settings.get("interview_questions_attachment_src")),
        "calendar_marks_cancelled": bool(settings.get("is_ical_add_cancelled_prefix")),
        "calendar_removes_cancelled": bool(settings.get("is_ical_delete_cancelled_events")),
        "note": "book_from_days_before null means no limit, and an empty booking_statuses "
        "means a parent can book in any stage. An interview type's id is the detail_id an "
        "interview automation event takes.",
    }


def location_view(names: Names, row: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": row.get("name"),
        "campus": names.campuses.get(row.get("campus")),
        "directions": row.get("hint_text") or "",
    }


def locations(app: App) -> dict[str, Any]:
    names = Names(app)
    return {
        "locations": [
            {**location_view(names, row), "has_image": bool(row.get("hint_image"))}
            for row in names.location_rows
        ]
    }


def interviewer_view(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": row.get("name"),
        "email": row.get("email"),
        "default_location": (row.get("default_location") or {}).get("name"),
        "hide_name_from_parents": bool(row.get("is_hide_interviewer_name")),
        "parents_can_book": bool(row.get("is_interview_booking_enabled")),
    }


def interviewers(app: App) -> dict[str, Any]:
    return {"interviewers": [interviewer_view(row) for row in Names(app).interviewer_rows]}


def availability_view(names: Names, row: dict[str, Any]) -> dict[str, Any]:
    view = {
        "interviewer": names.interviewers.get(row.get("interviewer"), row.get("interviewer")),
        "date": row.get("date"),
        "start": clock(row.get("start_time")),
        "end": clock(row.get("end_time")),
        "location": (row.get("location") or {}).get("name"),
        "interview_types": sorted(
            str(names.interview_types.get(kind, kind)) for kind in row.get("types") or []
        ),
        "interview_minutes": row.get("interview_duration_minutes"),
        "parent_minutes": row.get("parents_interview_duration"),
        "has_bookings": bool(row.get("has_bookings")),
    }
    if row.get("online_meeting_link"):
        view["online_meeting_link"] = row["online_meeting_link"]
    if row.get("meeting_instructions"):
        view["meeting_instructions_html"] = row["meeting_instructions"]
    return view


def find_interviewer(names: Names, name: str) -> dict[str, Any]:
    row = names.interviewer(name)
    if row is None:
        raise ToolError(
            f"No interviewer called {name!r}. Interviewers: "
            f"{choices(names.interviewers.values()) or 'none yet'}."
        )
    return row


def interview_availability(app: App, interviewer: str | None, include_past: bool) -> dict[str, Any]:
    names = Names(app)
    filters: dict[str, Any] = {"ordering": BY_DATE}
    if interviewer:
        filters["interviewer"] = find_interviewer(names, interviewer)["id"]
    if not include_past:
        filters["date_gte"] = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    rows = []
    for row in app.client.interviews.availabilities(page_size=100, **filters):
        if len(rows) == AVAILABILITY_LIMIT:
            break
        rows.append(availability_view(names, row))
    result: dict[str, Any] = {"availability_count": len(rows), "availability": rows}
    if len(rows) == AVAILABILITY_LIMIT:
        result["note"] = (
            f"Showing the first {AVAILABILITY_LIMIT}. Name an interviewer to narrow the list."
        )
    return result


def wanted_types(
    current: list[dict[str, Any]], interview_types: list[str] | None, rename: dict[str, str] | None
) -> list[dict[str, Any]]:
    rows = [dict(row) for row in current]
    renames = []
    for old, new in (rename or {}).items():
        match = [row for row in rows if same(old, row.get("name"))]
        if not match:
            raise ToolError(
                f"No interview type called {old!r}. Types: "
                f"{choices(row.get('name') for row in current)}."
            )
        if not new.strip():
            raise ToolError("An interview type needs a name.")
        if any(same(new, row.get("name")) and row is not match[0] for row in rows):
            raise ToolError(
                f"Another interview type is already called {new.strip()!r}. Rename that one first."
            )
        renames.append((match[0], new.strip()))
    for row, name in renames:
        row["name"] = name
    if interview_types is None:
        result = rows
    else:
        result = []
        for name in interview_types:
            if not name.strip():
                raise ToolError("An interview type needs a name.")
            match = [row for row in rows if same(name, row.get("name"))]
            result.append(match[0] if match else {"name": name.strip()})
        kept = {row.get("id") for row in result}
        stuck = [
            row.get("name")
            for row in rows
            if row.get("id") not in kept and not row.get("is_removable", True)
        ]
        if stuck:
            raise ToolError(
                f"{choices(stuck)} is used by an interview or by availability, so it cannot "
                "be removed. Keep it in interview_types."
            )
    labels = [str(row.get("name")).strip().lower() for row in result]
    if len(set(labels)) != len(labels):
        raise ToolError("Two interview types would have the same name.")
    if not result:
        raise ToolError("A school needs at least one interview type.")
    return result


def update_interview_settings(
    app: App,
    values: dict[str, Any],
    booking_statuses: list[str] | None,
    interview_types: list[str] | None,
    rename_types: dict[str, str] | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    names = Names(app)
    before = names.interview_settings
    after = dict(before)
    given = {name: value for name, value in values.items() if value is not None}
    for name, value in given.items():
        after[SETTING_KEYS[name]] = None if value == NO_LIMIT else value
    if booking_statuses is not None:
        after["booking_allowed_statuses"] = [names.status_id(label) for label in booking_statuses]
    if interview_types is not None or rename_types:
        after["interview_types"] = wanted_types(
            before.get("interview_types") or [], interview_types, rename_types
        )
    if not given and booking_statuses is None and interview_types is None and not rename_types:
        raise ToolError("Pass at least one setting to change.")
    if after["parents_interview_duration"] > after["interview_duration_minutes"]:
        raise ToolError("parent_minutes cannot be longer than interview_minutes.")
    opens = after.get("allow_to_book_starting_from_x_days_before")
    if opens is not None and opens <= after["allow_to_book_up_to_x_days_before"]:
        raise ToolError(
            "book_from_days_before must be more than book_until_days_before: booking opens "
            "that many days before the interview and closes the smaller number of days before."
        )
    extra: dict[str, Any] = {}
    if any(name in given for name in REMINDERS):
        extra["reminders"] = REMINDER_NOTE
    return finish(
        app,
        tool="enrolhq_update_interview_settings",
        changes=diff(settings_view(names, before), settings_view(names, after)),
        apply=apply,
        snapshot=before,
        extra=extra,
        write=lambda: client.interviews.update_settings(after),
    )


def save_location(
    app: App,
    name: str,
    campus: str | None,
    directions: str | None,
    new_name: str | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    names = Names(app)
    name = name.strip()
    if not name:
        raise ToolError("Give the location a name.")
    rows = names.location_rows
    row = next((item for item in rows if same(name, item.get("name"))), None)
    changes: dict[str, Any] = {}
    if campus is not None:
        changes["campus"] = find_campus(app, campus)["id"] if campus.strip() else None
    if directions is not None:
        changes["hint_text"] = directions
    if row is None:
        if new_name is not None:
            raise ToolError(f"No location called {name!r} to rename.")
        body = {"name": name, "campus": None, "hint_text": "", **changes}
        return finish(
            app,
            tool="enrolhq_save_location",
            changes=created(location_view(names, body)),
            apply=apply,
            extra={"location": name, "new": True},
            write=lambda: client.interviews.create_location(
                name, campus=body["campus"], hint_text=body["hint_text"]
            ),
        )
    if new_name is not None:
        if not new_name.strip():
            raise ToolError("Give the location a name.")
        if any(
            same(new_name, item.get("name")) and item.get("id") != row.get("id") for item in rows
        ):
            raise ToolError(f"Another location is already called {new_name.strip()!r}.")
        changes["name"] = new_name.strip()
    after = {**row, **changes}
    return finish(
        app,
        tool="enrolhq_save_location",
        changes=diff(location_view(names, row), location_view(names, after)),
        apply=apply,
        snapshot=row,
        extra={"location": row.get("name"), "new": False},
        write=lambda: client.interviews.update_location(row["id"], changes),
    )


def save_interviewer(
    app: App,
    name: str,
    email: str | None,
    default_location: str | None,
    hide_name_from_parents: bool | None,
    parents_can_book: bool | None,
    new_name: str | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    names = Names(app)
    name = name.strip()
    if not name:
        raise ToolError("Give the interviewer a name.")
    row = names.interviewer(name)
    changes: dict[str, Any] = {}
    shown: dict[str, Any] = {}
    if email is not None:
        changes["email"] = email.strip()
    if default_location is not None:
        location = (
            names.id_for(names.locations, default_location, "location")
            if default_location.strip()
            else None
        )
        changes["default_location"] = location
        shown["default_location"] = (
            None if location is None else {"name": names.locations[location]}
        )
    if hide_name_from_parents is not None:
        changes["is_hide_interviewer_name"] = hide_name_from_parents
    if parents_can_book is not None:
        changes["is_interview_booking_enabled"] = parents_can_book
    if row is None:
        if new_name is not None:
            raise ToolError(f"No interviewer called {name!r} to rename.")
        if not changes.get("email"):
            raise ToolError("A new interviewer needs an email address.")
        body = {
            "name": name,
            "default_location": None,
            "is_hide_interviewer_name": False,
            "is_interview_booking_enabled": True,
            **changes,
        }
        return finish(
            app,
            tool="enrolhq_save_interviewer",
            changes=created(interviewer_view({**body, **shown})),
            apply=apply,
            extra={"interviewer": name, "new": True},
            write=lambda: client.interviews.create_interviewer(
                name,
                body["email"],
                default_location=body["default_location"],
                is_hide_interviewer_name=body["is_hide_interviewer_name"],
                is_interview_booking_enabled=body["is_interview_booking_enabled"],
            ),
        )
    if new_name is not None:
        if not new_name.strip():
            raise ToolError("Give the interviewer a name.")
        if not same(new_name, name) and names.interviewer(new_name) is not None:
            raise ToolError(f"Another interviewer is already called {new_name.strip()!r}.")
        changes["name"] = new_name.strip()
    after = {**row, **changes, **shown}
    return finish(
        app,
        tool="enrolhq_save_interviewer",
        changes=diff(interviewer_view(row), interviewer_view(after)),
        apply=apply,
        snapshot=row,
        extra={"interviewer": row.get("name"), "new": False},
        write=lambda: client.interviews.update_interviewer(row["id"], changes),
    )


def wanted_dates(dates: list[str]) -> list[str]:
    if not dates:
        raise ToolError("Pass at least one date.")
    parsed = set()
    for text in dates:
        try:
            parsed.add(dt.date.fromisoformat(text.strip()))
        except ValueError:
            raise ToolError(f"{text!r} is not a date. Write dates as 2027-03-02.") from None
    if len(parsed) > DATES_LIMIT:
        raise ToolError(f"Keep it to {DATES_LIMIT} dates in one call.")
    return [day.isoformat() for day in sorted(parsed)]


def blocks_on(app: App, interviewer_id: Any, days: list[str]) -> list[dict[str, Any]]:
    last = dt.date.fromisoformat(days[-1]) + dt.timedelta(days=1)
    rows = app.client.interviews.availabilities(
        page_size=100,
        interviewer=interviewer_id,
        date_gte=days[0],
        date_lt=last.isoformat(),
        ordering=BY_DATE,
    )
    return [row for row in rows if row.get("date") in set(days)]


def span(row: dict[str, Any]) -> str:
    return f"{clock(row.get('start_time'))}-{clock(row.get('end_time'))}"


def add_interview_availability(
    app: App,
    interviewer: str,
    dates: list[str],
    start_time: str,
    end_time: str,
    location: str | None,
    interview_types: list[str] | None,
    online_meeting_link: str | None,
    meeting_instructions_html: str | None,
    interview_minutes: int | None,
    parent_minutes: int | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    names = Names(app)
    person = find_interviewer(names, interviewer)
    settings = names.interview_settings
    if location is not None:
        location_id = names.id_for(names.locations, location, "location")
    else:
        location_id = (person.get("default_location") or {}).get("id")
    if location_id is None:
        raise ToolError(
            f"{person.get('name')} has no default location, so name one. Locations: "
            f"{choices(names.locations.values()) or 'none yet, add one with enrolhq_save_location'}."
        )
    if interview_types is None and len(names.interview_types) != 1:
        raise ToolError(
            f"Name the interview types this time is for. Types: "
            f"{choices(names.interview_types.values())}."
        )
    kinds = list(names.interview_types)
    if interview_types is not None:
        kinds = [
            names.id_for(names.interview_types, kind, "interview type") for kind in interview_types
        ]
    if not kinds:
        raise ToolError("Name at least one interview type.")
    length = interview_minutes or settings.get("interview_duration_minutes") or 0
    parents = parent_minutes or min(settings.get("parents_interview_duration") or length, length)
    if parents > length:
        raise ToolError("parent_minutes cannot be longer than interview_minutes.")
    start, end = minutes(start_time), minutes(end_time)
    if end <= start:
        raise ToolError("end_time must be after start_time.")
    slots = (end - start) // length if length else 0
    if slots < 1:
        raise ToolError(f"{clock(start_time)}-{clock(end_time)} is shorter than one interview.")
    days = wanted_dates(dates)
    clashes = [
        f"{row.get('date')} {span(row)}"
        for row in blocks_on(app, person["id"], days)
        if minutes(row.get("start_time")) < end and start < minutes(row.get("end_time"))
    ]
    if clashes:
        raise ToolError(
            f"{person.get('name')} already has availability that overlaps: {', '.join(clashes)}. "
            "Leave those dates out, or remove them first with "
            "enrolhq_remove_interview_availability."
        )
    block = f"{clock(start_time)}-{clock(end_time)}, {slots} interview{'s' if slots != 1 else ''}"

    def create(day: str) -> Any:
        return client.interviews.create_availability(
            interviewer=person["id"],
            location=location_id,
            date=day,
            start_time=start_time,
            end_time=end_time,
            types=kinds,
            interview_duration_minutes=length,
            parents_interview_duration=parents,
            online_meeting_link=online_meeting_link or "",
            meeting_instructions=meeting_instructions_html or "",
        )

    extra: dict[str, Any] = {
        "interviewer": person.get("name"),
        "location": names.locations.get(location_id),
        "interview_types": sorted(str(names.interview_types[kind]) for kind in kinds),
        "interview_minutes": length,
        "parent_minutes": parents,
        "interviews_added": slots * len(days),
    }
    if settings.get("is_interview_booking_enabled") and person.get(
        "is_interview_booking_enabled", True
    ):
        extra["bookable"] = BOOKABLE_NOTE
    return finish(
        app,
        tool="enrolhq_add_interview_availability",
        changes=[{"field": day, "from": None, "to": block} for day in days],
        apply=apply,
        extra=extra,
        write=[lambda day=day: create(day) for day in days],
    )


def remove_interview_availability(
    app: App, interviewer: str, dates: list[str], apply: bool
) -> dict[str, Any]:
    client = app.client
    names = Names(app)
    person = find_interviewer(names, interviewer)
    days = wanted_dates(dates)
    rows = blocks_on(app, person["id"], days)
    if not rows:
        raise ToolError(f"{person.get('name')} has no availability on those dates.")
    booked = [f"{row.get('date')} {span(row)}" for row in rows if row.get("has_bookings")]
    if booked:
        raise ToolError(
            f"These times have interviews booked: {', '.join(booked)}. Cancel or move those "
            "interviews in EnrolHQ first, or leave the dates out."
        )
    return finish(
        app,
        tool="enrolhq_remove_interview_availability",
        changes=[
            {"field": f"{row.get('date')} {span(row)}", "from": "available", "to": None}
            for row in rows
        ],
        apply=apply,
        snapshot=rows,
        extra={"interviewer": person.get("name")},
        write=[lambda row=row: client.interviews.delete_availability(row["id"]) for row in rows],
    )


def register(add: Callable[..., None], app: App) -> None:
    def enrolhq_update_interview_settings(
        interview_minutes: Annotated[
            int | None, Field(ge=1, description="Length of one interview slot, in minutes.")
        ] = None,
        parent_minutes: Annotated[
            int | None,
            Field(
                ge=1,
                description="The part of the slot the family is in the room for, in minutes. "
                "Not longer than interview_minutes.",
            ),
        ] = None,
        parents_can_book: Annotated[
            bool | None, Field(description="Whether parents book their own interview.")
        ] = None,
        booking_statuses: Annotated[
            list[str] | None,
            Field(
                description="Journey stages in which a parent can book. Replaces the list. "
                "Empty means any stage."
            ),
        ] = None,
        parents_can_cancel: Annotated[
            bool | None, Field(description="Whether parents can cancel their booking.")
        ] = None,
        cancel_days_before: Annotated[
            int | None,
            Field(ge=0, description="Parents can cancel up to this many days before."),
        ] = None,
        book_from_days_before: Annotated[
            int | Literal["no limit"] | None,
            Field(
                description="Booking for a date opens this many days before it. "
                '"no limit" lets parents book any future date.'
            ),
        ] = None,
        book_until_days_before: Annotated[
            int | None,
            Field(ge=0, description="Booking for a date closes this many days before it."),
        ] = None,
        slots_offered_per_day: Annotated[
            int | None,
            Field(ge=1, description="The most open times a parent is offered on one day."),
        ] = None,
        days_offered: Annotated[
            int | None,
            Field(ge=1, description="The most days with open times a parent is offered."),
        ] = None,
        parent_reminder_hours: Annotated[
            int | None,
            Field(ge=1, description="Hours before the interview that the parent reminder fires."),
        ] = None,
        staff_reminder_hours: Annotated[
            int | None,
            Field(ge=1, description="Hours before the interview that the staff reminder fires."),
        ] = None,
        interview_types: Annotated[
            list[str] | None,
            Field(
                description="Every interview type the school should have. A new name is "
                "added and a type left out is removed. Leave it out to keep the types."
            ),
        ] = None,
        rename_types: Annotated[
            dict[str, str] | None,
            Field(description='Interview types to rename, as {"current name": "new name"}.'),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        values = {
            "interview_minutes": interview_minutes,
            "parent_minutes": parent_minutes,
            "parents_can_book": parents_can_book,
            "parents_can_cancel": parents_can_cancel,
            "cancel_days_before": cancel_days_before,
            "book_from_days_before": book_from_days_before,
            "book_until_days_before": book_until_days_before,
            "slots_offered_per_day": slots_offered_per_day,
            "days_offered": days_offered,
            "parent_reminder_hours": parent_reminder_hours,
            "staff_reminder_hours": staff_reminder_hours,
        }
        return update_interview_settings(
            app, values, booking_statuses, interview_types, rename_types, apply
        )

    def enrolhq_save_location(
        name: Annotated[str, Field(description="The location's name, such as Principal's Office.")],
        campus: Annotated[
            str | None,
            Field(description="The campus it is on. An empty string removes the campus."),
        ] = None,
        directions: Annotated[
            str | None, Field(description="How to find it, shown to parents with their booking.")
        ] = None,
        new_name: Annotated[
            str | None, Field(description="Rename an existing location to this.")
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return save_location(app, name, campus, directions, new_name, apply)

    def enrolhq_save_interviewer(
        name: Annotated[str, Field(description="The interviewer's name, as parents see it.")],
        email: Annotated[
            str | None,
            Field(description="Their email address. Needed for a new interviewer."),
        ] = None,
        default_location: Annotated[
            str | None,
            Field(
                description="The location they usually interview in. It must exist: add one "
                "with enrolhq_save_location. An empty string removes it."
            ),
        ] = None,
        hide_name_from_parents: Annotated[
            bool | None, Field(description="True hides the interviewer's name from parents.")
        ] = None,
        parents_can_book: Annotated[
            bool | None,
            Field(description="False stops parents booking this interviewer themselves."),
        ] = None,
        new_name: Annotated[
            str | None, Field(description="Rename an existing interviewer to this.")
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return save_interviewer(
            app,
            name,
            email,
            default_location,
            hide_name_from_parents,
            parents_can_book,
            new_name,
            apply,
        )

    def enrolhq_add_interview_availability(
        interviewer: Annotated[str, Field(description="The interviewer's name.")],
        dates: Annotated[
            list[str],
            Field(description="The dates, written as 2027-03-02. One block is added per date."),
        ],
        start_time: Annotated[str, Field(description="When the block starts, such as 09:00.")],
        end_time: Annotated[str, Field(description="When the block ends, such as 12:30.")],
        location: Annotated[
            str | None,
            Field(description="The location's name. Default: the interviewer's own."),
        ] = None,
        interview_types: Annotated[
            list[str] | None,
            Field(
                description="The interview types these times are for. Needed when the school "
                "has more than one type."
            ),
        ] = None,
        online_meeting_link: Annotated[
            str | None, Field(description="A video call link for online interviews.")
        ] = None,
        meeting_instructions_html: Annotated[
            str | None, Field(description="Instructions shown to the family, as HTML.")
        ] = None,
        interview_minutes: Annotated[
            int | None,
            Field(ge=1, description="Slot length for these blocks. Default: the school's."),
        ] = None,
        parent_minutes: Annotated[
            int | None,
            Field(ge=1, description="The family's part of each slot. Default: the school's."),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return add_interview_availability(
            app,
            interviewer,
            dates,
            start_time,
            end_time,
            location,
            interview_types,
            online_meeting_link,
            meeting_instructions_html,
            interview_minutes,
            parent_minutes,
            apply,
        )

    def enrolhq_remove_interview_availability(
        interviewer: Annotated[str, Field(description="The interviewer's name.")],
        dates: Annotated[
            list[str],
            Field(description="The dates to clear, written as 2027-03-02."),
        ],
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return remove_interview_availability(app, interviewer, dates, apply)

    add(enrolhq_update_interview_settings, read_only=False)
    add(enrolhq_save_location, read_only=False)
    add(enrolhq_save_interviewer, read_only=False)
    add(enrolhq_add_interview_availability, read_only=False)
    add(enrolhq_remove_interview_availability, read_only=False)
