from typing import Annotated, Any, Literal

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api import App, choices, custom_form, find_campus, grade_label, is_scalar
from .interviews import interview_availability, interview_settings, interviewers, locations
from .journey import journey_stages
from .names import Names, recipient_label, same
from .review_sheet import interview_pdf, interview_questions
from .scripts import custom_scripts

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
    "email_templates",
    "email_template",
    "email_signatures",
    "email_merge_tags",
    "automations",
    "automation",
    "automation_events",
    "journey_stages",
    "interview_settings",
    "interviewers",
    "interview_availability",
    "locations",
    "interview_questions",
    "interview_pdf",
    "custom_scripts",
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


def page_wording(names: Names, pages: list[dict[str, Any]], read: Any) -> Any:
    by_campus = {
        str(names.campuses.get(page.get("campus"), page.get("campus"))): read(page) or ""
        for page in pages
    }
    distinct = set(by_campus.values())
    return by_campus if len(distinct) > 1 else next(iter(distinct), "")


def form_settings(names: Names, definition: dict[str, Any]) -> dict[str, Any]:
    pages = definition.get("campus_cms_settings") or []
    return {
        "title": definition.get("title"),
        "slug": definition.get("form_slug"),
        "active": bool(definition.get("is_active")),
        "private": bool(definition.get("is_private")),
        "only_statuses": [
            names.statuses.get(status, status)
            for status in definition.get("allowed_application_statuses") or []
        ],
        "only_year_levels": [
            names.grades.get(grade, grade) for grade in definition.get("allowed_entry_grades") or []
        ],
        "only_entry_years": definition.get("allowed_entry_years") or [],
        "only_campuses": [
            names.campuses.get(campus, campus)
            for campus in definition.get("allowed_campuses") or []
        ],
        "introduction_html": page_wording(names, pages, lambda page: page.get("introductory_html")),
        "confirmation_html": page_wording(
            names,
            pages,
            lambda page: (page.get("after_submit_settings") or {}).get("confirmation_html"),
        ),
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
        "settings": form_settings(Names(app), definition),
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


def email_templates(app: App) -> dict[str, Any]:
    names = Names(app)
    grouped: dict[str, dict[str, Any]] = {}
    for row in names.templates:
        entry = grouped.setdefault(
            str(row.get("name")),
            {
                "name": row.get("name"),
                "recipients": [],
                "group": names.template_groups.get(row.get("group")),
                "kind": row.get("kind"),
                "subject": row.get("subject_template"),
            },
        )
        entry["recipients"].append(recipient_label(row.get("recipient_type")))
        if row.get("is_archived"):
            entry["is_archived"] = True
        if row.get("subject_template") != entry["subject"]:
            entry["subjects_differ"] = True
    return {
        "template_count": len(names.templates),
        "templates": sorted(grouped.values(), key=lambda e: (str(e["group"]), str(e["name"]))),
    }


def template_view(names: Names, row: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": row.get("name"),
        "group": names.template_groups.get(row.get("group")),
        "subject": row.get("subject_template"),
        "body_html": row.get("html_template"),
        "from_email": row.get("from_email") or "",
        "signature": names.signatures.get(row.get("signature")),
        "staff_recipients": row.get("staff_recipients") or [],
    }


def email_template(app: App, name: str | None) -> dict[str, Any]:
    if not name:
        raise ToolError("Name the email template: pass its name.")
    names = Names(app)
    rows = [row for row in names.templates if same(name, row.get("name"))]
    if not rows:
        raise ToolError(
            f"No email template called {name!r}. Read the email_templates area for the names."
        )
    templates = []
    for row in rows:
        full = app.client.email_templates.get(row["id"])
        templates.append(
            {
                **template_view(names, full),
                "recipient": recipient_label(full.get("recipient_type")),
                "kind": full.get("kind"),
                "system": bool(full.get("is_system")),
                "is_archived": bool(full.get("is_archived")),
                "attachments": [
                    item.get("attachment_file_name") for item in full.get("attachments") or []
                ],
            }
        )
    return {"templates": templates}


def email_signatures(app: App) -> dict[str, Any]:
    client = app.client
    return {
        "signatures": [
            {
                "name": row.get("name"),
                "body_html": client.email_templates.get_signature(row["id"]).get("html_template"),
            }
            for row in client.email_templates.signatures()
        ]
    }


def email_merge_tags(app: App, kind: str | None) -> dict[str, Any]:
    tags = app.client.email_templates.tags()
    counts: dict[str, int] = {}
    for tag in tags:
        counts[str(tag.get("kind"))] = counts.get(str(tag.get("kind")), 0) + 1
    if kind is None:
        return {
            "kinds": dict(sorted(counts.items())),
            "note": "Pass section with one kind to list its tags.",
        }
    rows = [tag for tag in tags if same(kind, tag.get("kind"))]
    if not rows:
        raise ToolError(f"No merge tag kind {kind!r}. Kinds: {choices(counts)}.")
    keys = (
        ("label", "label"),
        ("tag", "tag"),
        ("description", "description"),
        ("example", "example_result"),
    )
    return {
        "kind": rows[0].get("kind"),
        "tags": [{key: tag[source] for key, source in keys if tag.get(source)} for tag in rows],
    }


def automation_view(names: Names, row: dict[str, Any]) -> dict[str, Any]:
    trigger = row.get("trigger") or {}
    return {
        "name": row.get("name"),
        "active": bool(trigger.get("is_active")),
        "group": names.automation_groups.get(row.get("group")),
        "when": [names.event_view(code) for code in trigger.get("trigger_event_codes") or []],
        "cancel_when": [names.event_view(code) for code in trigger.get("cancel_event_codes") or []],
        "delay_hours": trigger.get("delay_hours") or 0,
        "email_templates": sorted(
            {
                str(names.template_names.get(template, template))
                for template in row.get("email_templates") or []
            }
        ),
        "set_status": names.statuses.get(row.get("target_application_status")),
        "only_statuses": [
            names.statuses.get(status, status)
            for status in row.get("allowed_application_statuses") or []
        ],
        "exclude_statuses": [
            names.statuses.get(status, status)
            for status in row.get("exclude_application_statuses") or []
        ],
        "only_year_levels": [
            names.grades.get(grade, grade) for grade in row.get("allowed_entry_grades") or []
        ],
        "only_entry_years": row.get("allowed_entry_years") or [],
        "only_campuses": [
            names.campuses.get(campus, campus) for campus in row.get("allowed_campuses") or []
        ],
    }


def managed_in_enrolhq(row: dict[str, Any]) -> dict[str, Any]:
    parts = {
        "sms_templates": len(row.get("carer_sms_templates") or []),
        "identity_lock_action": row.get("identity_lock_action"),
        "custom_category_options_set": len(row.get("custom_categories_options") or []),
        "only_custom_category_options": len(row.get("allowed_custom_categories_options") or []),
        "only_attendance_types": len(row.get("allowed_attendance_types") or []),
    }
    return {key: value for key, value in parts.items() if value}


def automations(app: App) -> dict[str, Any]:
    names = Names(app)
    rows = [
        {
            key: value
            for key, value in automation_view(names, row).items()
            if value not in ([], None)
        }
        for row in app.client.automations.list(page_size=1000)
    ]
    return {"automation_count": len(rows), "automations": rows}


def find_automation(app: App, name: str) -> dict[str, Any] | None:
    rows = app.client.automations.find(name)
    if len(rows) > 1:
        raise ToolError(
            f"{len(rows)} automations are called {name!r}. Rename them in EnrolHQ so each "
            "name is used once, then try again."
        )
    return rows[0] if rows else None


def automation(app: App, name: str | None) -> dict[str, Any]:
    if not name:
        raise ToolError("Name the automation: pass its name.")
    row = find_automation(app, name)
    if row is None:
        raise ToolError(f"No automation called {name!r}. Read the automations area for the names.")
    result = automation_view(Names(app), row)
    extras = managed_in_enrolhq(row)
    if extras:
        result["managed_in_enrolhq"] = extras
    return result


def automation_events(app: App) -> dict[str, Any]:
    names = Names(app)
    codes = names.event_codes
    hours = codes.get("reminder_hours_map") or {}
    rows = []
    for code, label in names.events.items():
        row: dict[str, Any] = {"event": label, "code": code}
        if names.needs(code):
            row["needs"] = names.needs(code)
        if code in codes.get("staff", []):
            row["about_staff"] = True
        if code in hours:
            row["fires_hours_before"] = hours[code]
        rows.append(row)
    return {
        "events": rows,
        "event_kinds": sorted(str(label) for label in names.kinds.values()),
        "note": "An event with needs must name that thing: event_kind and form take a name, "
        "detail_id takes the id EnrolHQ shows for the lead source, interview type or review.",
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
    name: str | None = None,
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
        "email_templates": lambda: email_templates(app),
        "email_template": lambda: email_template(app, name),
        "email_signatures": lambda: email_signatures(app),
        "email_merge_tags": lambda: email_merge_tags(app, section),
        "automations": lambda: automations(app),
        "automation": lambda: automation(app, name),
        "automation_events": lambda: automation_events(app),
        "journey_stages": lambda: journey_stages(app),
        "interview_settings": lambda: interview_settings(app),
        "interviewers": lambda: interviewers(app),
        "interview_availability": lambda: interview_availability(app, name, full),
        "locations": lambda: locations(app),
        "interview_questions": lambda: interview_questions(app),
        "interview_pdf": lambda: interview_pdf(app),
        "custom_scripts": lambda: custom_scripts(app),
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
            Field(
                description="For page_text: one section to return in full, such as enquiry. "
                "For email_merge_tags: one kind of tag, such as PROFILE."
            ),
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
            Field(
                description="For the form area: return every element in full, not a summary. "
                "For interview_availability: include past dates."
            ),
        ] = False,
        event: Annotated[
            str | None,
            Field(description="For events: one event's name, to list its sessions and details."),
        ] = None,
        name: Annotated[
            str | None,
            Field(
                description="For email_template and automation: its name. "
                "For interview_availability: one interviewer's name."
            ),
        ] = None,
    ) -> dict[str, Any]:
        return get_setup(app, area, campus, section, block, form, full, event, name)

    add(enrolhq_get_school_context, read_only=True)
    add(enrolhq_get_setup, read_only=True)
