import datetime as dt
from typing import Annotated, Any

from enrolhq import session
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from ..api import App, choices, find_campus
from ..changes import change, finish
from .read import clock
from .settings import APPLY

DETAILS = ("name", "kind", "campus", "description", "location", "attendees_limit_per_booking")
SESSION_KEYS = ("name", "end_time", "capacity", "registrations_limit")


class SessionInput(BaseModel):
    name: str = Field(description="Shown to families, for example Tuesday 9am tour.")
    date: str = Field(description="YYYY-MM-DD, in the school's time zone.")
    start_time: str = Field(description="HH:MM, 24-hour.")
    end_time: str | None = Field(default=None, description="HH:MM, 24-hour. Optional.")
    capacity: int = Field(ge=1, description="Most attendees across all bookings.")
    registrations_limit: int | None = Field(
        default=None, ge=1, description="Most bookings, one per family. Optional."
    )


def session_key(item: dict[str, Any]) -> tuple[Any, Any, Any]:
    start = item.get("start_time") or {}
    return (item.get("date"), str(start.get("HH")), str(start.get("mm")))


def session_line(item: dict[str, Any]) -> str:
    return (
        f"{item.get('date')} {clock(item.get('start_time'))} {item.get('name')} "
        f"(capacity {item.get('capacity')})"
    )


def build_sessions(sessions: list[SessionInput]) -> list[dict[str, Any]]:
    built = []
    for item in sessions:
        try:
            dt.date.fromisoformat(item.date)
        except ValueError as exc:
            raise ToolError(f"Session date {item.date!r} must be YYYY-MM-DD.") from exc
        try:
            built.append(
                session(
                    item.name,
                    item.date,
                    item.start_time,
                    item.end_time,
                    capacity=item.capacity,
                    registrations_limit=item.registrations_limit,
                )
            )
        except ValueError as exc:
            raise ToolError(
                f"Session {item.name!r}: times must be HH:MM in 24-hour form, such as 09:30."
            ) from exc
    return built


def save_event(
    app: App,
    name: str,
    kind: str,
    sessions: list[SessionInput],
    campus: str | None,
    description: str | None,
    location: str | None,
    attendees_limit_per_booking: int | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    if not sessions:
        raise ToolError("An event needs at least one session.")
    kinds = client.event_settings.get().get("event_kind_options", [])
    kind_row = next(
        (k for k in kinds if str(k.get("label") or "").lower() == kind.strip().lower()), None
    )
    if kind_row is None:
        raise ToolError(
            f"No event kind called {kind!r}. Kinds: {choices(k.get('label') for k in kinds)}. "
            "Add one with enrolhq_update_event_settings."
        )
    campus_row = find_campus(app, campus)
    built = build_sessions(sessions)
    details: dict[str, Any] = {"name": name, "kind": kind_row["id"], "campus": campus_row["id"]}
    if description is not None:
        details["description"] = description
    if location is not None:
        details["location"] = location
    if attendees_limit_per_booking is not None:
        details["attendees_limit_per_booking"] = attendees_limit_per_booking
    labels = {"kind": kind_row.get("label"), "campus": campus_row.get("name")}
    existing = client.events.find(name)
    if existing is None:
        changes = change("event", None, name) + change(
            "sessions_added", [], [session_line(item) for item in built]
        )
        return finish(
            app,
            tool="enrolhq_save_event",
            changes=changes,
            apply=apply,
            extra={"event": name, "action": "create", **labels},
            write=lambda: client.events.create({**details, "sessions": built}),
        )
    current = client.events.get(existing["id"])
    current_sessions = current.get("sessions") or []
    by_start = {session_key(item): item for item in current_sessions}
    added, updated = [], []
    for item in built:
        match = by_start.get(session_key(item))
        if match is None:
            added.append(item)
            continue
        item["id"] = match["id"]
        if any(item.get(key) != match.get(key) for key in SESSION_KEYS):
            updated.append(item)
    reused = {item["id"] for item in built if "id" in item}
    merged = built + [item for item in current_sessions if item.get("id") not in reused]
    changes: list[dict[str, Any]] = []
    for key in DETAILS:
        if key in details:
            changes += change(key, current.get(key), details[key])
    changes += change("sessions_added", [], [session_line(item) for item in added])
    changes += change("sessions_updated", [], [session_line(item) for item in updated])
    return finish(
        app,
        tool="enrolhq_save_event",
        changes=changes,
        apply=apply,
        snapshot=current,
        extra={
            "event": name,
            "action": "update",
            "sessions_kept": len(merged) - len(added),
            **labels,
        },
        write=lambda: client.events.update(
            current["id"], {**current, **details, "sessions": merged}
        ),
    )


def register(add: Any, app: App) -> None:
    def enrolhq_save_event(
        name: Annotated[str, Field(description="The event's name, such as Principal's Tour.")],
        kind: Annotated[str, Field(description="An existing event kind, such as School Tour.")],
        sessions: Annotated[
            list[SessionInput], Field(description="The sessions families can book.")
        ],
        campus: Annotated[
            str | None, Field(description="Campus name. Defaults to the main campus.")
        ] = None,
        description: Annotated[
            str | None, Field(description="Shown to families. Simple HTML is allowed.")
        ] = None,
        location: Annotated[
            str | None, Field(description="Where to go on the day. Simple HTML is allowed.")
        ] = None,
        attendees_limit_per_booking: Annotated[
            int | None, Field(ge=1, description="Most people in one booking.")
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return save_event(
            app,
            name,
            kind,
            sessions,
            campus,
            description,
            location,
            attendees_limit_per_booking,
            apply,
        )

    add(enrolhq_save_event, read_only=False)
