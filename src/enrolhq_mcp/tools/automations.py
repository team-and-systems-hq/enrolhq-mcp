from typing import Annotated, Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from ..api import App
from ..changes import diff, finish
from .emails import created
from .names import GroupStep, Names, group_note
from .read import automation_view, find_automation
from .settings import APPLY

BLANK: dict[str, Any] = {
    "group": None,
    "email_templates": [],
    "carer_sms_templates": [],
    "target_application_status": None,
    "identity_lock_action": "",
    "custom_categories_options": [],
    "exclude_application_statuses": [],
    "allowed_application_statuses": [],
    "allowed_entry_grades": [],
    "allowed_entry_years": [],
    "allowed_custom_categories_options": [],
    "allowed_attendance_types": [],
    "allowed_campuses": [],
}
ACTIONS = (
    "email_templates",
    "carer_sms_templates",
    "identity_lock_action",
    "custom_categories_options",
)
SENDS_EMAIL = (
    "While this automation is on, EnrolHQ emails these templates by itself each time the "
    "event happens. Nobody presses send."
)


class EventInput(BaseModel):
    event: str = Field(
        description="The event's name or code, as the automation_events area lists it."
    )
    event_kind: str | None = Field(
        default=None, description="For an event booking event: the event kind, such as Open Day."
    )
    form: str | None = Field(default=None, description="For a custom form event: the form's title.")
    detail_id: str | None = Field(
        default=None,
        description="For a lead, interview or review event: the id of the lead source, "
        "interview type or review.",
    )


def names_match(left: str, right: str) -> bool:
    return left.strip().lower() == right.strip().lower()


def event_codes(names: Names, events: list[EventInput]) -> list[str]:
    codes: list[str] = []
    for item in events:
        code = names.event_code(item.event, item.event_kind, item.form, item.detail_id)
        if code not in codes:
            codes.append(code)
    return codes


def save_automation(
    app: App,
    name: str,
    when: list[EventInput] | None,
    cancel_when: list[EventInput] | None,
    delay_hours: int | None,
    email_templates: list[str] | None,
    set_status: str | None,
    only_statuses: list[str] | None,
    exclude_statuses: list[str] | None,
    only_year_levels: list[str | int] | None,
    only_entry_years: list[int] | None,
    only_campuses: list[str] | None,
    group: str | None,
    active: bool | None,
    new_name: str | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    names = Names(app)
    trigger: dict[str, Any] = {}
    patch: dict[str, Any] = {}
    if when is not None:
        if not when:
            raise ToolError("An automation needs at least one event to start it.")
        trigger["trigger_event_codes"] = event_codes(names, when)
    if cancel_when is not None:
        trigger["cancel_event_codes"] = event_codes(names, cancel_when)
    if delay_hours is not None:
        trigger["delay_hours"] = delay_hours
    if active is not None:
        trigger["is_active"] = active
    if email_templates is not None:
        ids: list[Any] = []
        for template in email_templates:
            ids += [item for item in names.template_ids(template) if item not in ids]
        patch["email_templates"] = ids
    if set_status is not None:
        patch["target_application_status"] = (
            names.status_id(set_status) if set_status.strip() else None
        )
    if only_statuses is not None:
        patch["allowed_application_statuses"] = [names.status_id(item) for item in only_statuses]
    if exclude_statuses is not None:
        patch["exclude_application_statuses"] = [names.status_id(item) for item in exclude_statuses]
    if only_year_levels is not None:
        patch["allowed_entry_grades"] = [names.grade_id(item) for item in only_year_levels]
    if only_entry_years is not None:
        patch["allowed_entry_years"] = only_entry_years
    if only_campuses is not None:
        patch["allowed_campuses"] = [
            names.id_for(names.campuses, item, "campus") for item in only_campuses
        ]
    if group is not None:
        patch["group"] = names.group_id(names.automation_groups, group) if group.strip() else None
    if new_name is not None:
        patch["name"] = new_name.strip()
    current = find_automation(app, name)
    renamed = new_name is not None and current is not None and not names_match(name, new_name)
    clash = client.automations.find(str(new_name)) if renamed else []
    if clash:
        raise ToolError(f"An automation called {clash[0].get('name')!r} already exists.")
    if current is None:
        if "trigger_event_codes" not in trigger or new_name is not None:
            raise ToolError(
                f"No automation called {name!r}. To create it, pass when with at least one "
                "event. Read the automations area for the names."
            )
        body = {
            **BLANK,
            "name": name.strip(),
            **patch,
            "trigger": {"cancel_event_codes": [], "delay_hours": 0, "is_active": False, **trigger},
        }
    else:
        if not patch and not trigger:
            raise ToolError("Pass at least one thing to change.")
        body = {**current, **patch, "trigger": {**(current.get("trigger") or {}), **trigger}}
    has_action = body.get("target_application_status") is not None or any(
        body.get(key) for key in ACTIONS
    )
    if body["trigger"].get("is_active") and not has_action:
        raise ToolError(
            "An automation that is on needs something to do. Pass email_templates or "
            "set_status, or leave it off."
        )
    after = automation_view(names, body)
    extra: dict[str, Any] = {
        "automation": after["name"],
        "action": "create" if current is None else "update",
        "active": after["active"],
        **group_note(body),
    }
    if after["active"] and after["email_templates"]:
        extra["warning"] = SENDS_EMAIL
    group_step = GroupStep(body, client.automations.ensure_group)
    if current is None:
        return finish(
            app,
            tool="enrolhq_save_automation",
            changes=created(after),
            apply=apply,
            extra=extra,
            write=[*group_step.steps(), lambda: client.automations.create(group_step.fill(body))],
        )
    return finish(
        app,
        tool="enrolhq_save_automation",
        changes=diff(automation_view(names, current), after),
        apply=apply,
        snapshot=current,
        extra=extra,
        write=[
            *group_step.steps(),
            lambda: client.automations.update(current["id"], group_step.fill(body)),
        ],
    )


def register(add: Any, app: App) -> None:
    def enrolhq_save_automation(
        name: Annotated[str, Field(description="The automation's name.")],
        when: Annotated[
            list[EventInput] | None,
            Field(description="The events that start it. Any one of them is enough."),
        ] = None,
        cancel_when: Annotated[
            list[EventInput] | None,
            Field(description="Events that stop a run that is still waiting out its delay."),
        ] = None,
        delay_hours: Annotated[
            int | None,
            Field(ge=0, description="Hours to wait after the event before acting. 0 acts at once."),
        ] = None,
        email_templates: Annotated[
            list[str] | None,
            Field(description="Names of the email templates to send. Replaces the list."),
        ] = None,
        set_status: Annotated[
            str | None,
            Field(
                description="Move the student to this application status. An empty string "
                "removes the status change."
            ),
        ] = None,
        only_statuses: Annotated[
            list[str] | None,
            Field(description="Run only for students in these statuses. Empty means any."),
        ] = None,
        exclude_statuses: Annotated[
            list[str] | None, Field(description="Never run for students in these statuses.")
        ] = None,
        only_year_levels: Annotated[
            list[str | int] | None,
            Field(description="Run only for these year levels. Empty means any."),
        ] = None,
        only_entry_years: Annotated[
            list[int] | None,
            Field(description="Run only for these entry years. Empty means any."),
        ] = None,
        only_campuses: Annotated[
            list[str] | None, Field(description="Run only for these campuses. Empty means any.")
        ] = None,
        group: Annotated[
            str | None,
            Field(
                description="An automation group's name. A group that does not exist is "
                "created. An empty string removes the automation from its group."
            ),
        ] = None,
        active: Annotated[
            bool | None,
            Field(
                description="Turn it on or off. A new automation starts off unless this is true."
            ),
        ] = None,
        new_name: Annotated[
            str | None, Field(description="Rename an existing automation to this.")
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return save_automation(
            app,
            name,
            when,
            cancel_when,
            delay_hours,
            email_templates,
            set_status,
            only_statuses,
            exclude_statuses,
            only_year_levels,
            only_entry_years,
            only_campuses,
            group,
            active,
            new_name,
            apply,
        )

    add(enrolhq_save_automation, read_only=False)
