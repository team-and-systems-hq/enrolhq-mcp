import asyncio
import json
import sys
from typing import Any
from urllib.parse import urlsplit

from mcp import Client

from enrolhq_mcp.api import LOCAL_HOSTS, App
from enrolhq_mcp.config import Settings
from enrolhq_mcp.server import build_server

FORM = "MCP Check Form"
NEW_FORM = "MCP Check New Form"
EVENT = "MCP Check Tour"
TEMPLATE = "MCP Check Follow-up"
SIGNATURE = "MCP Check Registrar"
AUTOMATION = "MCP Check Automation"
STEPS = [
    {
        "title": "Consent",
        "name": "consent",
        "elements": [
            {
                "element_type": "HTML",
                "name": "intro",
                "content": "<div>Please answer each question.</div>",
            },
            {
                "element_type": "RADIO",
                "name": "photo_ok",
                "label": "Photos of my child may be published",
                "is_required": True,
                "options": ["Yes", "No"],
            },
            {"element_type": "INPUT", "name": "caption_name", "label": "Name to use in captions"},
            {
                "element_type": "CHECKBOX",
                "name": "agree",
                "label": "Declaration",
                "is_required": True,
                "options": ["I have read the media policy"],
            },
        ],
    },
    {
        "title": "Sign",
        "name": "sign",
        "elements": [{"element_type": "SIGNATURE", "name": "signature"}],
    },
]


class Checker:
    def __init__(self, client: Client) -> None:
        self.client = client
        self.failures: list[str] = []
        self.passed = 0

    async def tool(self, tool_name: str, /, **arguments: Any) -> dict[str, Any] | None:
        result = await self.client.call_tool(tool_name, arguments)
        if result.is_error:
            self.failures.append(
                f"{tool_name} {json.dumps(arguments)[:200]}: {result.content[0].text}"
            )
            return None
        if result.structured_content is not None:
            return result.structured_content
        return {"text": result.content[0].text}

    async def read(self, area: str, **options: Any) -> dict[str, Any]:
        result = await self.tool("enrolhq_get_setup", area=area, **options)
        return (result or {}).get("settings") or {}

    async def change(self, tool_name: str, /, **arguments: Any) -> None:
        preview = await self.tool(tool_name, **arguments)
        if preview is None:
            return
        self.expect(f"{tool_name} preview saves nothing", preview.get("applied") is False, preview)
        self.expect(f"{tool_name} preview lists changes", bool(preview.get("changes")), preview)
        applied = await self.tool(tool_name, **arguments, apply=True)
        if applied is not None:
            self.expect(f"{tool_name} applies", applied.get("applied") is True, applied)

    def expect(self, label: str, condition: bool, detail: Any = None) -> None:
        if condition:
            self.passed += 1
            return
        self.failures.append(f"{label}: {json.dumps(detail, default=str)[:600]}")


async def check(run: Checker) -> None:
    context = await run.tool("enrolhq_get_school_context") or {}
    run.expect("context names the school", bool((context.get("school") or {}).get("name")), context)
    run.expect("context says saving is on", context.get("saving_enabled") is True, context)
    campus = (context.get("campuses") or [{}])[0].get("name")
    run.expect("context lists a campus", bool(campus), context)
    for area in ("event_settings", "events", "forms"):
        await run.tool("enrolhq_get_setup", area=area)

    await run.change(
        "enrolhq_update_school_details",
        name="MCP Check School",
        timezone="Pacific/Auckland",
        country_code="NZ",
    )
    details = await run.read("school_details")
    run.expect(
        "school details were saved",
        (details.get("name"), details.get("timezone"), details.get("country_code"))
        == ("MCP Check School", "Pacific/Auckland", "NZ"),
        details,
    )

    await run.change("enrolhq_update_campus", changes={"telephone": "+6490000000"})
    run.expect(
        "campus telephone was saved",
        (await run.read("campus")).get("telephone") == "+6490000000",
    )

    await run.change(
        "enrolhq_update_branding",
        primary_color="#0B2341",
        secondary_color="#8B7347",
        header_themes={"enq": "light"},
    )
    branding = await run.read("branding")
    run.expect(
        "branding was saved",
        (branding.get("primary_color"), branding.get("secondary_color")) == ("#0B2341", "#8B7347")
        and (branding.get("header_themes") or {}).get("enq") == "light",
        branding,
    )

    await run.change(
        "enrolhq_update_page_text", changes={"enquiry": {"page_header": "Enquire now"}}
    )
    section = await run.read("page_text", section="enquiry")
    run.expect(
        "page wording was saved",
        (section.get("enquiry") or {}).get("page_header") == "Enquire now",
        section,
    )

    levels = (await run.read("year_levels")).get("year_levels") or []
    level = next((row for row in levels if row.get("entry_grade") == 13), levels[-1])
    await run.change(
        "enrolhq_update_year_levels",
        levels=[
            {"year_level": level["year_level"], "available": True, "entry_years": [2031, 2030]}
        ],
    )
    after = (await run.read("year_levels")).get("year_levels") or []
    saved = next(row for row in after if row.get("entry_grade") == level["entry_grade"])
    run.expect(
        "year level was saved",
        saved["not_offered_at"] == [] and set(saved["offered_at"].values()) == {"2030-2031"},
        saved,
    )

    parent = (await run.read("fields", block="parent")).get("fields") or {}
    run.expect("parent.how_hear has options", "options" in (parent.get("how_hear") or {}), parent)
    await run.change(
        "enrolhq_update_field",
        block="parent",
        field="how_hear",
        options=["Website", "Open Day", "MCP check"],
    )
    parent = (await run.read("fields", block="parent")).get("fields") or {}
    run.expect(
        "field options were saved",
        (parent.get("how_hear") or {}).get("options") == ["Website", "Open Day", "MCP check"],
        parent.get("how_hear"),
    )

    await run.change("enrolhq_update_event_settings", add_kinds=["School Tour"])
    kinds = [
        k.get("label") for k in (await run.read("event_settings")).get("event_kind_options", [])
    ]
    run.expect("event kind was added", "School Tour" in kinds, kinds)

    first = {"name": "First tour", "date": "2031-03-04", "start_time": "09:30", "capacity": 20}
    second = {
        "name": "Second tour",
        "date": "2031-03-11",
        "start_time": "13:00",
        "end_time": "14:00",
        "capacity": 15,
        "registrations_limit": 6,
    }
    await run.change(
        "enrolhq_save_event",
        name=EVENT,
        kind="School Tour",
        sessions=[first],
        description="<p>A guided tour.</p>",
        location="<p>Main reception</p>",
        attendees_limit_per_booking=4,
    )
    await run.change(
        "enrolhq_save_event",
        name=EVENT,
        kind="School Tour",
        sessions=[{**first, "capacity": 25}, second],
    )
    event = (await run.read("events", event=EVENT)).get("event") or {}
    run.expect(
        "event has both sessions",
        [(s["date"], s["start_time"], s["capacity"]) for s in event.get("sessions", [])]
        == [("2031-03-04", "09:30", 25), ("2031-03-11", "13:00", 15)],
        event,
    )
    run.expect("event keeps its kind", event.get("kind") == "School Tour", event)
    listed = (await run.read("events")).get("events") or []
    run.expect("event is in the list", EVENT in [row.get("name") for row in listed], listed)

    guide = await run.tool("enrolhq_get_form_guide") or {}
    run.expect("the form guide is returned", "custom form" in json.dumps(guide), guide)
    await run.change("enrolhq_save_form_draft", form=FORM, steps=STEPS)
    draft = await run.read("form", form=FORM)
    run.expect(
        "the draft was saved unpublished",
        draft.get("latest_version_is_published") is False
        and [step["name"] for step in draft.get("steps", [])] == ["consent", "sign"],
        draft,
    )
    await run.change("enrolhq_publish_form", form=FORM, activate=True)
    published = await run.read("form", form=FORM, full=True)
    run.expect(
        "the form was published and made active",
        published.get("latest_version_is_published") is True and published.get("is_active") is True,
        published,
    )
    elements = [e.get("name") for step in published.get("steps", []) for e in step["elements"]]
    run.expect(
        "the published form has every element",
        elements == ["intro", "photo_ok", "caption_name", "agree", "signature"],
        elements,
    )

    await run.change("enrolhq_create_form", title=NEW_FORM, steps=STEPS)
    await run.change(
        "enrolhq_update_form_settings",
        form=NEW_FORM,
        only_entry_years=[2031],
        only_year_levels=[level["year_level"]],
        only_campuses=[campus],
        introduction_html="<p>Please complete every step.</p>",
        confirmation_html="<p>Thank you.</p>",
    )
    created = await run.read("form", form=NEW_FORM)
    settings = created.get("settings") or {}
    run.expect(
        "the new form starts as an inactive draft",
        (created.get("is_active"), created.get("latest_version_is_published")) == (False, False)
        and [step["name"] for step in created.get("steps", [])] == ["consent", "sign"],
        created,
    )
    run.expect(
        "form settings were saved",
        settings.get("only_entry_years") == [2031]
        and settings.get("only_year_levels") == [level["year_level"]]
        and settings.get("only_campuses") == [campus]
        and settings.get("introduction_html") == "<p>Please complete every step.</p>"
        and settings.get("confirmation_html") == "<p>Thank you.</p>",
        settings,
    )
    await run.change("enrolhq_publish_form", form=NEW_FORM, activate=True)
    await run.change(
        "enrolhq_update_form_settings", form=NEW_FORM, active=False, title=NEW_FORM + " 2"
    )
    renamed = await run.read("form", form=NEW_FORM + " 2")
    run.expect(
        "the form was renamed and switched off with its steps kept",
        renamed.get("is_active") is False
        and [step["name"] for step in renamed.get("steps", [])] == ["consent", "sign"],
        renamed,
    )

    listed = (await run.read("email_templates")).get("templates") or []
    run.expect("email templates are listed", bool(listed), listed)
    tag_kinds = (await run.read("email_merge_tags")).get("kinds") or {}
    run.expect("merge tag kinds are listed", "PROFILE" in tag_kinds, tag_kinds)
    tags = (await run.read("email_merge_tags", section="profile")).get("tags") or []
    run.expect(
        "merge tags are listed",
        "{{ profile.first_name }}" in [tag.get("tag") for tag in tags],
        tags[:3],
    )
    await run.change(
        "enrolhq_save_email_signature",
        name=SIGNATURE,
        body_html="<div>{{ campus.registrar_name }}</div>",
    )
    await run.change(
        "enrolhq_save_email_signature", name=SIGNATURE, body_html="<div>{{ campus.email }}</div>"
    )
    signatures = (await run.read("email_signatures")).get("signatures") or []
    run.expect(
        "the signature was saved",
        {"name": SIGNATURE, "body_html": "<div>{{ campus.email }}</div>"} in signatures,
        signatures,
    )
    await run.change(
        "enrolhq_save_email_template",
        name=TEMPLATE,
        subject="Any questions about {{ school.settings.name }}?",
        body_html="<div>Dear {{ profile.parents_salutation }},</div>",
        signature=SIGNATURE,
    )
    await run.change(
        "enrolhq_save_email_template",
        name=TEMPLATE,
        subject="A question about {{ profile.first_name }}",
        group="MCP Check Group",
    )
    saved = (await run.read("email_template", name=TEMPLATE)).get("templates") or []
    run.expect(
        "the template was created, then changed",
        [
            (
                t["group"],
                t["recipient"],
                t["subject"],
                t["body_html"],
                t["signature"],
                t["built_in"],
            )
            for t in saved
        ]
        == [
            (
                "MCP Check Group",
                "All Carers",
                "A question about {{ profile.first_name }}",
                "<div>Dear {{ profile.parents_salutation }},</div>",
                SIGNATURE,
                False,
            )
        ],
        saved,
    )
    built_in = next((row for row in listed if row.get("kind") == "ENQUIRY_PARENT"), None)
    run.expect("the enquiry template exists", built_in is not None, listed[:5])
    if built_in is not None:
        await run.change(
            "enrolhq_save_email_template",
            name=built_in["name"],
            subject="Thank you for enquiring at {{ school.settings.name }}",
        )
        versions = (await run.read("email_template", name=built_in["name"])).get("templates")
        run.expect(
            "every version of a built-in template was changed",
            bool(versions)
            and {t["subject"] for t in versions}
            == {"Thank you for enquiring at {{ school.settings.name }}"},
            versions,
        )
    broken = await run.client.call_tool(
        "enrolhq_save_email_template",
        {"name": TEMPLATE, "body_html": "{% if %}broken", "apply": True},
    )
    run.expect(
        "a body EnrolHQ cannot render is refused",
        broken.is_error and "Nothing was saved" in broken.content[0].text,
        broken.content[0].text,
    )

    events = (await run.read("automation_events")).get("events") or []
    run.expect(
        "automation events are listed with what they need",
        {"event": "Enquiry Form Submitted", "code": "ENQUIRY_FORM_SUBMITTED"} in events
        and any(row.get("needs") == "event_kind" for row in events)
        and any(row.get("needs") == "form" for row in events),
        events[:5],
    )
    status = (context.get("application_statuses") or [""])[0]
    await run.change(
        "enrolhq_save_automation",
        name=AUTOMATION,
        when=[
            {"event": "Enquiry Form Submitted"},
            {"event": "EVENT_BOOKING_FORM_SUBMITTED", "event_kind": "School Tour"},
            {"event": "Custom Form Submitted", "form": FORM},
        ],
        cancel_when=[{"event": "EOI_SUBMITTED"}],
        delay_hours=72,
        email_templates=[TEMPLATE],
        only_entry_years=[2031],
        only_campuses=[campus],
        group="MCP Check Reminders",
    )
    automation = await run.read("automation", name=AUTOMATION)
    run.expect(
        "the automation was created switched off",
        automation.get("active") is False
        and automation.get("group") == "MCP Check Reminders"
        and automation.get("when")
        == [
            {"event": "Enquiry Form Submitted"},
            {"event": "Event Booking Form Submitted", "event_kind": "School Tour"},
            {"event": "Custom Form Submitted", "form": FORM},
        ]
        and automation.get("delay_hours") == 72
        and automation.get("email_templates") == [TEMPLATE]
        and automation.get("only_entry_years") == [2031]
        and automation.get("only_campuses") == [campus],
        automation,
    )
    await run.change(
        "enrolhq_save_automation",
        name=AUTOMATION,
        active=True,
        delay_hours=24,
        set_status=status,
        only_year_levels=[level["year_level"]],
    )
    automation = await run.read("automation", name=AUTOMATION)
    run.expect(
        "the automation was changed and switched on, keeping the rest",
        automation.get("active") is True
        and automation.get("delay_hours") == 24
        and automation.get("set_status") == status
        and automation.get("only_year_levels") == [level["year_level"]]
        and automation.get("email_templates") == [TEMPLATE]
        and len(automation.get("when") or []) == 3,
        automation,
    )
    await run.change("enrolhq_save_automation", name=AUTOMATION, active=False, set_status="")
    automation = await run.read("automation", name=AUTOMATION)
    run.expect(
        "the automation was switched off",
        automation.get("active") is False and automation.get("set_status") is None,
        automation,
    )
    listed_automations = (await run.read("automations")).get("automations") or []
    run.expect(
        "the automation is in the list",
        AUTOMATION in [row.get("name") for row in listed_automations],
        listed_automations,
    )


async def main() -> int:
    app = App(Settings.from_env())
    host = urlsplit(app.client.base_url).hostname
    if host not in LOCAL_HOSTS:
        print(
            f"Refusing to run against {host}: this check changes settings and is for a local test server only."
        )
        return 2
    async with Client(build_server(app)) as client:
        run = Checker(client)
        await check(run)
    log = app.settings.data_dir / "changes.jsonl"
    entries = log.read_text().splitlines() if log.exists() else []
    print(f"checks passed: {run.passed}")
    print(f"changes recorded: {len(entries)}")
    for failure in run.failures:
        print(f"FAILED {failure}")
    return 1 if run.failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
