import keyword
from typing import Annotated, Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api import App, custom_form
from ..changes import change, diff, finish
from ..texts import FORM_GUIDE
from .settings import APPLY

CHOICE_TYPES = {"SELECT", "RADIO", "CHECKBOX"}
QUESTION_TYPES = {"INPUT", "TEXTAREA"} | CHOICE_TYPES
LABELLED_TYPES = QUESTION_TYPES | {"NON_PARENT_SIGNATURE", "DOCUMENTS"}
CONTENT_TYPES = {"HTML", "PARENT_2_NOT_APPLICABLE_HTML"}
SIGNATURE_SETTINGS = {
    "is_enabled": True,
    "is_identification_documents_required": False,
    "is_principal_signature_visible": False,
    "sole_parent_html": "",
}


def check_name(name: Any, where: str) -> str:
    valid = (
        isinstance(name, str)
        and name.isidentifier()
        and name == name.lower()
        and name.isascii()
        and not keyword.iskeyword(name)
    )
    if not valid:
        raise ToolError(
            f"{where}: the name {name!r} must be lower-case letters, digits and underscores, "
            "and must not start with a digit."
        )
    return name


def prepare_element(element: Any, where: str) -> dict[str, Any]:
    if not isinstance(element, dict) or "element_type" not in element or "name" not in element:
        raise ToolError(f"{where}: every element needs element_type and name.")
    kind = element["element_type"]
    item = {"is_enabled": True, "css_class": "", "css_style": "", **element}
    label = f"{where}, element {element['name']!r}"
    if kind in LABELLED_TYPES:
        if not str(item.get("label") or "").strip():
            raise ToolError(f"{label}: a {kind} element needs a label.")
        item.setdefault("description", "")
        item.setdefault("is_required", False)
    if kind in CHOICE_TYPES:
        options = item.get("options")
        usable = (
            isinstance(options, list)
            and options
            and all(isinstance(option, str) and option.strip() for option in options)
        )
        if not usable:
            raise ToolError(f"{label}: a {kind} element needs a non-empty list of text options.")
    if kind in CONTENT_TYPES and not str(item.get("content") or "").strip():
        raise ToolError(f"{label}: a {kind} element needs content.")
    if kind == "SIGNATURE":
        item.setdefault("signature_settings", dict(SIGNATURE_SETTINGS))
    return item


def prepare_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not steps:
        raise ToolError("A form needs at least one step.")
    step_names: set[str] = set()
    element_names: set[str] = set()
    prepared = []
    for index, step in enumerate(steps, 1):
        where = f"Step {index}"
        if not isinstance(step, dict) or not all(k in step for k in ("title", "name", "elements")):
            raise ToolError(f"{where}: every step needs title, name and elements.")
        name = check_name(step["name"], where)
        if name in step_names:
            raise ToolError(f"{where}: the step name {name!r} is used twice.")
        step_names.add(name)
        elements = step["elements"]
        if not isinstance(elements, list) or not elements:
            raise ToolError(f"{where}: a step needs at least one element.")
        items = []
        for element in elements:
            item = prepare_element(element, where)
            element_name = check_name(item["name"], where)
            if element_name in element_names:
                raise ToolError(
                    f"{where}: the element name {element_name!r} is already used in this form."
                )
            element_names.add(element_name)
            items.append(item)
        prepared.append({**step, "elements": items})
    return prepared


def elements_by_name(steps: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {element.get("name"): element for step in steps for element in step.get("elements", [])}


def save_form_draft(
    app: App,
    form: str,
    steps: list[dict[str, Any]],
    field_overrides: dict[str, dict[str, Any]] | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    row = custom_form(app, form)
    prepared = prepare_steps(steps)
    if field_overrides:
        problems = client.forms.check_local_fields(field_overrides)
        if problems:
            raise ToolError(f"The field overrides have problems: {'; '.join(problems)}.")
    definition = client.forms.definition(row["id"])
    schema = definition.get("schema") or {}
    current = schema.get("schema_data") or []
    before = elements_by_name(current)
    after = elements_by_name(prepared)
    changes = change(
        "steps", [step.get("title") for step in current], [step["title"] for step in prepared]
    )
    changes += change("elements_added", [], [name for name in after if name not in before])
    changes += change("elements_removed", [name for name in before if name not in after], [])
    changes += change(
        "elements_changed",
        [],
        [name for name in after if name in before and after[name] != before[name]],
    )
    if field_overrides is not None:
        changes += diff(
            {"field_overrides": schema.get("local_fields_settings") or {}},
            {"field_overrides": field_overrides},
        )
    return finish(
        app,
        tool="enrolhq_save_form_draft",
        changes=changes,
        apply=apply,
        snapshot=definition,
        extra={
            "form": definition.get("title"),
            "preview_page": f"https://{app.host}/preview/form/{definition.get('form_slug')}/",
            "replaces_an_unpublished_draft": bool(current) and not schema.get("is_published"),
        },
        write=lambda: client.forms.save_schema(
            row["id"], prepared, local_fields_settings=field_overrides, publish=False
        ),
    )


def publish_form(app: App, form: str, activate: bool, apply: bool) -> dict[str, Any]:
    client = app.client
    row = custom_form(app, form)
    definition = client.forms.definition(row["id"])
    schema = definition.get("schema") or {}
    steps = schema.get("schema_data") or []
    if not steps:
        raise ToolError(
            f"{definition.get('title')!r} has no steps yet. Save a draft with "
            "enrolhq_save_form_draft first."
        )
    changes = change("published", bool(schema.get("is_published")), True)
    if activate:
        changes += change("is_active", bool(definition.get("is_active")), True)
    return finish(
        app,
        tool="enrolhq_publish_form",
        changes=changes,
        apply=apply,
        snapshot=definition,
        extra={
            "form": definition.get("title"),
            "steps": [step.get("title") for step in steps],
            "element_count": len(elements_by_name(steps)),
        },
        write=lambda: client.forms.save_schema(
            row["id"],
            steps,
            publish=True,
            settings={"is_active": True} if activate else None,
        ),
    )


def register(add: Any, app: App) -> None:
    def enrolhq_get_form_guide() -> str:
        return FORM_GUIDE

    def enrolhq_save_form_draft(
        form: Annotated[str, Field(description="The custom form's title or slug.")],
        steps: Annotated[
            list[dict[str, Any]],
            Field(
                description="Every step of the form, each with title, name and elements, as "
                "the form building guide describes. This replaces the form's current steps."
            ),
        ],
        field_overrides: Annotated[
            dict[str, dict[str, Any]] | None,
            Field(
                description="Per-form field settings, keyed by block then field. Omit to keep "
                "the form's current overrides."
            ),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return save_form_draft(app, form, steps, field_overrides, apply)

    def enrolhq_publish_form(
        form: Annotated[str, Field(description="The custom form's title or slug.")],
        activate: Annotated[
            bool, Field(description="Also make the form active, so families can open it.")
        ] = False,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return publish_form(app, form, activate, apply)

    add(enrolhq_get_form_guide, read_only=True)
    add(enrolhq_save_form_draft, read_only=False)
    add(enrolhq_publish_form, read_only=False)
