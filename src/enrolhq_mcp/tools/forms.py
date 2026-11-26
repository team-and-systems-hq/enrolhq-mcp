import keyword
import re
from typing import Annotated, Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api import App, custom_form, find_campus
from ..changes import change, diff, finish
from ..texts import FORM_GUIDE
from .campuses import slug_for
from .names import Names, same
from .read import form_settings
from .settings import APPLY

SLUG = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*")
AUDIENCE = (
    "allowed_application_statuses",
    "allowed_entry_grades",
    "allowed_entry_years",
    "allowed_campuses",
)
SLUG_LIMIT = 64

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
    check_overrides(app, field_overrides)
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


def check_overrides(app: App, field_overrides: dict[str, dict[str, Any]] | None) -> None:
    if not field_overrides:
        return
    problems = app.client.forms.check_local_fields(field_overrides)
    if problems:
        raise ToolError(f"The field overrides have problems: {'; '.join(problems)}.")


def create_form(
    app: App,
    title: str,
    steps: list[dict[str, Any]],
    slug: str | None,
    field_overrides: dict[str, dict[str, Any]] | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    title = title.strip()
    slug = (slug or slug_for(title)).strip().lower()[:SLUG_LIMIT].strip("-")
    if not title or not SLUG.fullmatch(slug):
        raise ToolError(
            "Give the form a title, and a slug of lower-case letters, digits and hyphens."
        )
    for row in client.forms.list(page_size=1000):
        built_in = row.get("kind") not in (None, "CUSTOM")
        if same(title, row.get("title")) and built_in:
            raise ToolError(
                f"{row.get('title')!r} is the name of a built-in form. Give the new form "
                "another title."
            )
        if same(title, row.get("title")):
            raise ToolError(
                f"A form called {row.get('title')!r} already exists. Change its steps with "
                "enrolhq_save_form_draft."
            )
        if slug == row.get("form_slug"):
            raise ToolError(
                f"The address {slug!r} is already used by the form {row.get('title')!r}. "
                "Pass another slug."
            )
    prepared = prepare_steps(steps)
    check_overrides(app, field_overrides)
    campus = find_campus(app, None)
    changes = change("form", None, title) + change("slug", None, slug)
    changes += change("steps", [], [step["title"] for step in prepared])
    changes += change("elements_added", [], list(elements_by_name(prepared)))
    return finish(
        app,
        tool="enrolhq_create_form",
        changes=changes,
        apply=apply,
        extra={
            "form": title,
            "preview_page": f"https://{app.host}/preview/form/{slug}/",
            "starts": "Inactive and unpublished. Families cannot open it until it is "
            "published with enrolhq_publish_form.",
        },
        write=lambda: client.forms.create(
            title, slug, prepared, campus["id"], local_fields_settings=field_overrides
        ),
    )


def update_form_settings(
    app: App,
    form: str,
    title: str | None,
    slug: str | None,
    active: bool | None,
    private: bool | None,
    only_statuses: list[str] | None,
    only_year_levels: list[str | int] | None,
    only_entry_years: list[int] | None,
    only_campuses: list[str] | None,
    introduction_html: str | None,
    confirmation_html: str | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    names = Names(app)
    row = custom_form(app, form)
    definition = client.forms.definition(row["id"])
    patch: dict[str, Any] = {}
    if title is not None:
        patch["title"] = title.strip()
    if slug is not None:
        patch["form_slug"] = slug.strip().lower()
    if active is not None:
        patch["is_active"] = active
    if private is not None:
        patch["is_private"] = private
    if only_statuses is not None:
        patch["allowed_application_statuses"] = [names.status_id(item) for item in only_statuses]
    if only_year_levels is not None:
        patch["allowed_entry_grades"] = [names.grade_id(item) for item in only_year_levels]
    if only_entry_years is not None:
        patch["allowed_entry_years"] = only_entry_years
    if only_campuses is not None:
        patch["allowed_campuses"] = [
            names.id_for(names.campuses, item, "campus") for item in only_campuses
        ]
    if introduction_html is not None or confirmation_html is not None:
        pages = []
        confirms = False
        for page in definition.get("campus_cms_settings") or []:
            page = dict(page)
            after = page.get("after_submit_settings") or {}
            if introduction_html is not None:
                page["introductory_html"] = introduction_html
            if confirmation_html is not None and after.get("action") == "SHOW_CONFIRMATION":
                page["after_submit_settings"] = {**after, "confirmation_html": confirmation_html}
                confirms = True
            pages.append(page)
        if confirmation_html is not None and not confirms:
            raise ToolError(
                "This form sends parents to another page after they submit, so it shows no "
                "confirmation text."
            )
        patch["campus_cms_settings"] = pages
    if not patch:
        raise ToolError("Pass at least one setting to change.")
    after_definition = {**definition, **patch}
    audience = {key for key in patch if key in AUDIENCE and patch[key]}
    if after_definition.get("is_private") and audience:
        raise ToolError(
            "A private form is reached only through a link staff send, so it cannot be "
            "limited to statuses, year levels, entry years or campuses."
        )
    creates_students = after_definition.get("is_profile_creation_allowed")
    if creates_students and "allowed_application_statuses" in audience:
        raise ToolError(
            "This form creates new student records, so it cannot be limited to statuses."
        )
    if after_definition.get("is_private"):
        after_definition.update({key: [] for key in AUDIENCE})
    return finish(
        app,
        tool="enrolhq_update_form_settings",
        changes=diff(form_settings(names, definition), form_settings(names, after_definition)),
        apply=apply,
        snapshot=definition,
        extra={"form": after_definition.get("title")},
        write=lambda: client.forms.update_definition(row["id"], after_definition),
    )


def register(add: Any, app: App) -> None:
    def enrolhq_get_form_guide() -> str:
        return FORM_GUIDE

    def enrolhq_create_form(
        title: Annotated[str, Field(description="The form's title, shown to staff and parents.")],
        steps: Annotated[
            list[dict[str, Any]],
            Field(
                description="Every step of the form, each with title, name and elements, as "
                "the form building guide describes."
            ),
        ],
        slug: Annotated[
            str | None,
            Field(description="The form's web address. Defaults to the title in lower case."),
        ] = None,
        field_overrides: Annotated[
            dict[str, dict[str, Any]] | None,
            Field(description="Per-form field settings, keyed by block then field."),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return create_form(app, title, steps, slug, field_overrides, apply)

    def enrolhq_update_form_settings(
        form: Annotated[str, Field(description="The custom form's title or slug.")],
        title: Annotated[str | None, Field(description="A new title.")] = None,
        slug: Annotated[
            str | None, Field(description="A new web address. Old links stop working.")
        ] = None,
        active: Annotated[
            bool | None,
            Field(description="Whether families can open the form. It must be published first."),
        ] = None,
        private: Annotated[
            bool | None,
            Field(
                description="A private form is only reached through a link staff send. "
                "Making a form private clears who it is shown to."
            ),
        ] = None,
        only_statuses: Annotated[
            list[str] | None,
            Field(description="Show only to students in these statuses. Empty means any."),
        ] = None,
        only_year_levels: Annotated[
            list[str | int] | None,
            Field(description="Show only to these year levels. Empty means any."),
        ] = None,
        only_entry_years: Annotated[
            list[int] | None,
            Field(description="Show only to these entry years. Empty means any."),
        ] = None,
        only_campuses: Annotated[
            list[str] | None, Field(description="Show only to these campuses. Empty means any.")
        ] = None,
        introduction_html: Annotated[
            str | None,
            Field(description="HTML shown above the form's first step, on every campus's page."),
        ] = None,
        confirmation_html: Annotated[
            str | None,
            Field(
                description="HTML shown after the parent submits, on every campus's page that "
                "shows a confirmation."
            ),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return update_form_settings(
            app,
            form,
            title,
            slug,
            active,
            private,
            only_statuses,
            only_year_levels,
            only_entry_years,
            only_campuses,
            introduction_html,
            confirmation_html,
            apply,
        )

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
    add(enrolhq_create_form, read_only=False)
    add(enrolhq_save_form_draft, read_only=False)
    add(enrolhq_update_form_settings, read_only=False)
    add(enrolhq_publish_form, read_only=False)
