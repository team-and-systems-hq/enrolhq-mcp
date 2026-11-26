from typing import Annotated, Any, Literal

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api import App, choices, custom_form, find_campus, grade_label, is_scalar

Area = Literal[
    "school_details",
    "campus",
    "branding",
    "page_text",
    "year_levels",
    "fields",
    "event_settings",
    "events",
    "forms",
    "form",
]

FORMS = ("eoi", "enr", "enq", "evt")
TEXT_PREVIEW = 120
SESSION_LIMIT = 60
EVENT_LIMIT = 30


def school_context(app: App) -> dict[str, Any]:
    client = app.client
    school = client.school.get()
    region = school.get("school") or {}
    grades = client.entry_grade_settings.get().get("entry_grade_settings", [])
    statuses = client.reference_data.application_status_settings()
    kinds = client.event_settings.get().get("event_kind_options", [])
    return {
        "school": {
            "name": school.get("name"),
            "address": app.host,
            "timezone": region.get("tzname"),
            "country_code": (region.get("country") or {}).get("alpha_2_code"),
        },
        "saving_enabled": app.settings.allow_apply,
        "campuses": [
            {"name": campus.get("name"), "is_default": bool(campus.get("is_default"))}
            for campus in client.campuses.list()
        ],
        "year_levels_offered": [
            grade_label(row)
            for row in grades
            if any(c.get("is_available") for c in row.get("campus_entry_years_settings", []))
        ],
        "application_statuses": [
            status.get("status_label") or status.get("default_status_label")
            for status in statuses
            if status.get("is_status_enabled")
        ],
        "event_kinds": [kind.get("label") for kind in kinds if kind.get("is_enabled", True)],
    }


def outline(value: Any) -> Any:
    if isinstance(value, str) and len(value) > TEXT_PREVIEW:
        return f"{value[:TEXT_PREVIEW]}... ({len(value)} characters)"
    if isinstance(value, dict):
        return {"keys": sorted(value)}
    if isinstance(value, list):
        return {"items": len(value)}
    return value


def school_details(app: App) -> dict[str, Any]:
    school = app.client.school.get()
    region = school.get("school") or {}
    return {
        "name": school.get("name"),
        "timezone": region.get("tzname"),
        "country_code": (region.get("country") or {}).get("alpha_2_code"),
        "other": {
            key: value for key, value in school.items() if key != "name" and is_scalar(value)
        },
        "lists_managed_in_enrolhq": {
            key: len(value) for key, value in school.items() if isinstance(value, list)
        },
    }


def campus_details(app: App, campus: str | None) -> dict[str, Any]:
    row = app.client.campuses.get(find_campus(app, campus)["id"])
    images = row.get("cms_images") or {}
    hidden = ("cms_images", "staff_with_access")
    details = {key: value for key, value in row.items() if key not in hidden}
    details["staff_with_access_count"] = len(row.get("staff_with_access") or [])
    details["images_set"] = sorted(slot for slot, value in images.items() if value)
    return details


def branding(app: App) -> dict[str, Any]:
    look = app.client.look_and_feel.get()
    library = {font.get("id"): font.get("name") for font in look.get("font_library", [])}
    return {
        "primary_color": (look.get("palette") or {}).get("primary_color"),
        "secondary_color": (look.get("palette") or {}).get("secondary_color"),
        "header_themes": look.get("form_header_themes"),
        "fonts": {slot: library.get(font) for slot, font in (look.get("fonts") or {}).items()},
        "font_library": sorted(name for name in library.values() if name),
    }


def page_text(app: App, section: str | None) -> dict[str, Any]:
    settings = app.client.cms_settings.get()
    if section is None:
        return {key: outline(value) for key, value in settings.items()}
    if section not in settings:
        raise ToolError(f"No page_text section {section!r}. Sections: {choices(settings)}.")
    return {section: settings[section]}


def years_text(years: list[int]) -> str:
    ordered = sorted(set(years))
    if not ordered:
        return "none"
    spans = [[ordered[0], ordered[0]]]
    for year in ordered[1:]:
        if year == spans[-1][1] + 1:
            spans[-1][1] = year
        else:
            spans.append([year, year])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in spans)


def entry_years(setting: dict[str, Any]) -> str | dict[str, str]:
    by_form = {form: years_text(setting.get(f"{form}_entry_years", [])) for form in FORMS}
    return by_form["eoi"] if len(set(by_form.values())) == 1 else by_form


def year_levels(app: App) -> dict[str, Any]:
    client = app.client
    data = client.entry_grade_settings.get()
    names = {campus.get("id"): campus.get("name") for campus in client.campuses.list()}
    levels = []
    for row in data.get("entry_grade_settings", []):
        settings = row.get("campus_entry_years_settings", [])
        levels.append(
            {
                "year_level": grade_label(row),
                "entry_grade": row.get("entry_grade"),
                "offered_at": {
                    str(names.get(setting.get("campus"), setting.get("campus"))): entry_years(
                        setting
                    )
                    for setting in settings
                    if setting.get("is_available")
                },
                "not_offered_at": [
                    names.get(setting.get("campus"), setting.get("campus"))
                    for setting in settings
                    if not setting.get("is_available")
                ],
            }
        )
    return {
        "first_grade_age": data.get("first_grade_age"),
        "is_entry_year_disabled": data.get("is_entry_year_disabled"),
        "year_levels": levels,
    }


def fields(app: App, block: str | None) -> dict[str, Any]:
    settings = app.client.metafields.field_settings()
    if block is None:
        return {
            "blocks": {
                name: sorted(field for field in body if field != "_meta")
                for name, body in settings.items()
                if isinstance(body, dict)
            }
        }
    if block not in settings:
        raise ToolError(f"No field block {block!r}. Blocks: {choices(settings)}.")
    body = settings[block]
    return {
        "block": block,
        "permanent_fields": (body.get("_meta") or {}).get("permanent", []),
        "fields": {name: value for name, value in body.items() if name != "_meta"},
    }


def session_row(session: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": session.get("name"),
        "date": session.get("date"),
        "start_time": clock(session.get("start_time")),
        "end_time": clock(session.get("end_time")),
        "capacity": session.get("capacity"),
        "registrations_limit": session.get("registrations_limit"),
    }


def events(app: App, event: str | None) -> dict[str, Any]:
    client = app.client
    kinds = {
        kind.get("id"): kind.get("label")
        for kind in client.event_settings.get().get("event_kind_options", [])
    }
    campuses = {campus.get("id"): campus.get("name") for campus in client.campuses.list()}
    rows = []
    for item in client.events.list():
        sessions = sorted(item.get("sessions") or [], key=lambda s: str(s.get("date")))
        row = {
            "name": item.get("name"),
            "kind": kinds.get(item.get("kind"), item.get("kind")),
            "campus": campuses.get(item.get("campus"), item.get("campus")),
            "is_unlisted": item.get("is_unlisted"),
            "session_count": len(sessions),
            "first_session": sessions[0].get("date") if sessions else None,
            "last_session": sessions[-1].get("date") if sessions else None,
        }
        if event is not None and str(item.get("name") or "").lower() == event.strip().lower():
            return {
                "event": {
                    **row,
                    "description": item.get("description"),
                    "location": item.get("location"),
                    "attendees_limit_per_booking": item.get("attendees_limit_per_booking"),
                    "sessions": [session_row(session) for session in sessions[-SESSION_LIMIT:]],
                }
            }
        rows.append(row)
    if event is not None:
        raise ToolError(
            f"No event called {event!r}. Events: {choices(row['name'] for row in rows)}."
        )
    rows.sort(key=lambda row: str(row["last_session"] or ""), reverse=True)
    result: dict[str, Any] = {"event_count": len(rows), "events": rows[:EVENT_LIMIT]}
    if len(rows) > EVENT_LIMIT:
        result["note"] = (
            f"Showing the {EVENT_LIMIT} events with the latest sessions. "
            "Name an event to see it in full."
        )
    return result


def clock(value: Any) -> str | None:
    if isinstance(value, dict) and "HH" in value:
        return f"{value['HH']}:{value.get('mm', '00')}"
    return value


def forms(app: App) -> dict[str, Any]:
    return {
        "forms": [
            {
                "title": row.get("title"),
                "slug": row.get("form_slug"),
                "kind": row.get("kind"),
                "is_active": row.get("is_active"),
            }
            for row in app.client.forms.list(page_size=1000)
        ]
    }


def form_details(app: App, form: str | None, full: bool) -> dict[str, Any]:
    if not form:
        raise ToolError("Name the form: pass its title in the form argument.")
    row = custom_form(app, form)
    definition = app.client.forms.definition(row["id"])
    schema = definition.get("schema") or {}
    steps = schema.get("schema_data") or []
    result = {
        "title": definition.get("title"),
        "slug": definition.get("form_slug"),
        "is_active": definition.get("is_active"),
        "latest_version_is_published": bool(schema.get("is_published")),
        "field_overrides": schema.get("local_fields_settings") or {},
    }
    if full:
        return {**result, "steps": steps}
    return {
        **result,
        "steps": [
            {
                "title": step.get("title"),
                "name": step.get("name"),
                "elements": [
                    {
                        "element_type": element.get("element_type"),
                        "name": element.get("name"),
                        "label": outline(element.get("label")),
                    }
                    for element in step.get("elements", [])
                ],
            }
            for step in steps
        ],
    }


def get_setup(
    app: App,
    area: str,
    campus: str | None,
    section: str | None,
    block: str | None,
    form: str | None,
    full: bool,
    event: str | None = None,
) -> dict[str, Any]:
    readers = {
        "school_details": lambda: school_details(app),
        "campus": lambda: campus_details(app, campus),
        "branding": lambda: branding(app),
        "page_text": lambda: page_text(app, section),
        "year_levels": lambda: year_levels(app),
        "fields": lambda: fields(app, block),
        "event_settings": lambda: app.client.event_settings.get(),
        "events": lambda: events(app, event),
        "forms": lambda: forms(app),
        "form": lambda: form_details(app, form, full),
    }
    return {"school": app.host, "area": area, "settings": readers[area]()}


def register(add: Any, app: App) -> None:
    def enrolhq_get_school_context() -> dict[str, Any]:
        return school_context(app)

    def enrolhq_get_setup(
        area: Annotated[Area, Field(description="The part of the set-up to read.")],
        campus: Annotated[
            str | None,
            Field(description="Campus name, for the campus area. Defaults to the main campus."),
        ] = None,
        section: Annotated[
            str | None,
            Field(description="For page_text: one section to return in full, such as enquiry."),
        ] = None,
        block: Annotated[
            str | None,
            Field(description="For fields: one block to return in full, such as parent."),
        ] = None,
        form: Annotated[
            str | None, Field(description="For the form area: the form's title or slug.")
        ] = None,
        full: Annotated[
            bool,
            Field(description="For the form area: return every element in full, not a summary."),
        ] = False,
        event: Annotated[
            str | None,
            Field(description="For events: one event's name, to list its sessions and details."),
        ] = None,
    ) -> dict[str, Any]:
        return get_setup(app, area, campus, section, block, form, full, event)

    add(enrolhq_get_school_context, read_only=True)
    add(enrolhq_get_setup, read_only=True)
