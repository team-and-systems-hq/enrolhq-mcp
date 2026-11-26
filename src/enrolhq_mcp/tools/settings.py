import copy
import re
from typing import Annotated, Any

from enrolhq import Replace
from enrolhq.resources.base import deep_merge
from enrolhq.resources.look_and_feel import FONT_SLOTS, FORM_CODES
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from ..api import App, choices, find_campus, grade_label, is_scalar, pick
from ..changes import change, diff, finish
from .read import FORMS, entry_years

HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
THEMES = ("dark", "light")
INPUT_TYPES = ("INPUT", "TEXTAREA", "SELECT", "MULTISELECT", "CHECKBOX", "RADIO")
Scalar = str | int | float | bool | None

APPLY = Annotated[
    bool,
    Field(description="False returns a preview and saves nothing. True saves the change."),
]


class YearLevelChange(BaseModel):
    year_level: str | int = Field(
        description="The year level's label, such as Year 7, or its entry grade number."
    )
    available: bool | None = Field(
        default=None, description="Whether families can choose this year level."
    )
    entry_years: list[int] | None = Field(
        default=None,
        description="Entry years offered, such as [2027, 2028]. Applies to every form.",
    )
    label: str | None = Field(
        default=None,
        description="A new label for the year level. An empty string restores the default.",
    )
    campus: str | None = Field(
        default=None,
        description="Limit the change to one campus. Without it the change covers every campus.",
    )


def check_patch(current: Any, patch: dict[str, Any], *, what: str, path: str = "") -> None:
    for key, value in patch.items():
        where = f"{path}.{key}" if path else key
        if not isinstance(current, dict) or key not in current:
            available = choices(current) if isinstance(current, dict) else "none"
            raise ToolError(f"No {what} called {where!r}. Available here: {available}.")
        existing = current[key]
        if isinstance(value, list) or isinstance(existing, list):
            raise ToolError(f"{where!r} is a list, which this tool does not change.")
        if isinstance(value, dict):
            if existing is None:
                continue
            if not isinstance(existing, dict):
                raise ToolError(f"{where!r} takes a single value, not a group of settings.")
            check_patch(existing, value, what=what, path=where)
        elif isinstance(existing, dict):
            raise ToolError(f"{where!r} is a group of settings. Pass the keys inside it.")


def update_school_details(
    app: App,
    name: str | None,
    timezone: str | None,
    country_code: str | None,
    other: dict[str, Scalar] | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    before = client.school.get()
    region = before.get("school") or {}
    patch: dict[str, Any] = {}
    region_patch: dict[str, Any] = {}
    changes: list[dict[str, Any]] = []
    if name is not None:
        patch["name"] = name
        changes += change("name", before.get("name"), name)
    if timezone is not None:
        region_patch["tzname"] = timezone
        changes += change("timezone", region.get("tzname"), timezone)
    if country_code is not None:
        code = country_code.strip().upper()
        region_patch["country"] = Replace({"alpha_2_code": code})
        changes += change("country_code", (region.get("country") or {}).get("alpha_2_code"), code)
    if region_patch:
        patch["school"] = region_patch
    single_values = sorted(
        key for key, value in before.items() if key != "name" and is_scalar(value)
    )
    for key, value in (other or {}).items():
        if key not in single_values or not is_scalar(value):
            raise ToolError(
                f"{key!r} is not a single-value school setting. Settings: {choices(single_values)}."
            )
        patch[key] = value
        changes += change(key, before[key], value)
    if not patch:
        raise ToolError("Pass at least one value to change.")
    return finish(
        app,
        tool="enrolhq_update_school_details",
        changes=changes,
        apply=apply,
        snapshot=before,
        write=lambda: client.school.update_fields(patch),
    )


def campus_view(campus: dict[str, Any]) -> dict[str, Any]:
    view = {key: value for key, value in campus.items() if key != "cms_images"}
    address = view.get("residential_address")
    if isinstance(address, dict) and isinstance(address.get("country"), dict):
        view["residential_address"] = {
            **address,
            "country": address["country"].get("alpha_2_code"),
        }
    return view


def update_campus(
    app: App, changes_in: dict[str, Any], campus: str | None, apply: bool
) -> dict[str, Any]:
    client = app.client
    if "cms_images" in changes_in:
        raise ToolError("Logos and other images are set with enrolhq_set_campus_images.")
    if not changes_in:
        raise ToolError("Pass at least one value to change.")
    row = find_campus(app, campus)
    before = client.campuses.get(row["id"])
    check_patch(before, changes_in, what="campus setting")
    merged = dict(changes_in)
    address = merged.get("residential_address")
    if isinstance(address, dict) and isinstance(address.get("country"), dict):
        merged["residential_address"] = {**address, "country": Replace(address["country"])}
    after = deep_merge(before, merged)
    return finish(
        app,
        tool="enrolhq_update_campus",
        changes=diff(campus_view(before), campus_view(after)),
        apply=apply,
        snapshot=before,
        extra={"campus": row.get("name")},
        write=lambda: client.campuses.update_fields(row["id"], changes_in),
    )


def update_branding(
    app: App,
    primary_color: str | None,
    secondary_color: str | None,
    header_themes: dict[str, str] | None,
    fonts: dict[str, str | None] | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    before = client.look_and_feel.get()
    palette = before.get("palette") or {}
    current_themes = before.get("form_header_themes") or {}
    current_fonts = before.get("fonts") or {}
    library = before.get("font_library") or []
    names = {font.get("id"): font.get("name") for font in library}
    changes: list[dict[str, Any]] = []
    colours: dict[str, str] = {}
    for key, value in (("primary_color", primary_color), ("secondary_color", secondary_color)):
        if value is None:
            continue
        if not HEX.match(value):
            raise ToolError(f"{key} must look like #0B2341, got {value!r}.")
        colours[key] = value
        changes += change(key, palette.get(key), value)
    themes: dict[str, str] = {}
    for code, theme in (header_themes or {}).items():
        if code not in FORM_CODES:
            raise ToolError(f"No form type {code!r}. Form types: {choices(FORM_CODES)}.")
        if theme not in THEMES:
            raise ToolError(f"The header theme for {code!r} must be dark or light.")
        themes[code] = theme
        changes += change(f"header_themes.{code}", current_themes.get(code), theme)
    slots: dict[str, Any] = {}
    for slot, font in (fonts or {}).items():
        if slot not in FONT_SLOTS:
            raise ToolError(f"No font slot {slot!r}. Slots: {choices(FONT_SLOTS)}.")
        if font is None:
            slots[slot] = None
        else:
            match = next(
                (f for f in library if str(f.get("name") or "").lower() == font.strip().lower()),
                None,
            )
            if match is None:
                raise ToolError(
                    f"No font called {font!r} in the font library. Library: "
                    f"{choices(names.values()) or 'empty'}. Fonts are uploaded in EnrolHQ."
                )
            slots[slot] = match["id"]
        changes += change(
            f"fonts.{slot}", names.get(current_fonts.get(slot)), names.get(slots[slot])
        )
    if not (colours or themes or slots):
        raise ToolError("Pass at least one colour, header theme or font.")

    def write() -> None:
        if colours:
            client.look_and_feel.set_palette(**colours)
        if themes:
            client.look_and_feel.set_form_header_themes(**themes)
        if slots:
            client.look_and_feel.set_fonts(**slots)

    return finish(
        app,
        tool="enrolhq_update_branding",
        changes=changes,
        apply=apply,
        snapshot=before,
        write=write,
    )


def update_page_text(app: App, changes_in: dict[str, Any], apply: bool) -> dict[str, Any]:
    client = app.client
    if not changes_in:
        raise ToolError("Pass at least one value to change.")
    before = client.cms_settings.get()
    check_patch(before, changes_in, what="page_text setting")
    after = deep_merge(before, changes_in)
    return finish(
        app,
        tool="enrolhq_update_page_text",
        changes=diff(before, after),
        apply=apply,
        snapshot=before,
        write=lambda: client.cms_settings.update_fields(changes_in),
    )


def find_grade(rows: list[dict[str, Any]], wanted: str | int) -> dict[str, Any]:
    text = str(wanted).strip()
    if re.fullmatch(r"-?\d+", text):
        match = next((row for row in rows if row.get("entry_grade") == int(text)), None)
    else:
        match = next(
            (
                row
                for row in rows
                if text.lower()
                in (
                    str(row.get("label") or "").strip().lower(),
                    str(row.get("default_label") or "").strip().lower(),
                )
            ),
            None,
        )
    if match is None:
        labels = ", ".join(grade_label(row) for row in rows)
        raise ToolError(f"No year level {wanted!r}. Year levels: {labels}.")
    return match


def levels_view(data: dict[str, Any], names: dict[Any, Any]) -> dict[str, Any]:
    view: dict[str, Any] = {"first_grade_age": data.get("first_grade_age")}
    for row in data.get("entry_grade_settings", []):
        key = str(row.get("default_label") or f"grade {row.get('entry_grade')}")
        level: dict[str, Any] = {"label": row.get("label")}
        for setting in row.get("campus_entry_years_settings", []):
            campus = str(names.get(setting.get("campus"), setting.get("campus") or "campus"))
            level[campus] = {
                "available": bool(setting.get("is_available")),
                "entry_years": entry_years(setting),
            }
        view[key] = level
    return view


def update_year_levels(
    app: App, levels: list[YearLevelChange], first_grade_age: int | None, apply: bool
) -> dict[str, Any]:
    client = app.client
    if not levels and first_grade_age is None:
        raise ToolError("Pass at least one year level change or first_grade_age.")
    before = client.entry_grade_settings.get()
    after = copy.deepcopy(before)
    rows = after.get("entry_grade_settings", [])
    campuses = list(client.campuses.list())
    names = {campus.get("id"): campus.get("name") for campus in campuses}
    for item in levels:
        row = find_grade(rows, item.year_level)
        if item.label is not None:
            row["label"] = item.label
        targets = row.get("campus_entry_years_settings", [])
        if item.campus is not None:
            campus_id = pick(campuses, item.campus, key="name", what="campus")["id"]
            targets = [setting for setting in targets if setting.get("campus") == campus_id]
        for setting in targets:
            if item.available is not None:
                setting["is_available"] = item.available
            if item.entry_years is not None:
                for form in FORMS:
                    setting[f"{form}_entry_years"] = sorted(set(item.entry_years))
    if first_grade_age is not None:
        after["first_grade_age"] = first_grade_age
    return finish(
        app,
        tool="enrolhq_update_year_levels",
        changes=diff(levels_view(before, names), levels_view(after, names)),
        apply=apply,
        snapshot=before,
        write=lambda: client.entry_grade_settings.update(after),
    )


def without_disabled(settings: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in settings.items() if key != "disabled_options"}


def update_field(
    app: App,
    block: str,
    field: str,
    label: str | None,
    enabled: dict[str, bool] | None,
    mandatory: dict[str, bool] | None,
    options: list[str] | None,
    apply: bool,
    input_type: str | None = None,
) -> dict[str, Any]:
    client = app.client
    settings = client.metafields.field_settings()
    if block not in settings:
        raise ToolError(f"No field block {block!r}. Blocks: {choices(settings)}.")
    current = settings[block].get(field) if field != "_meta" else None
    if not isinstance(current, dict):
        available = choices(name for name in settings[block] if name != "_meta")
        raise ToolError(f"No field {field!r} in {block}. Fields: {available}.")
    patch: dict[str, Any] = {}
    if label is not None:
        patch["label"] = label
    for key, flags in (("enabled", enabled), ("mandatory", mandatory)):
        if flags is None:
            continue
        known = current.get(key) or {}
        unknown = set(flags) - set(known)
        if unknown:
            raise ToolError(
                f"{block}.{field} has no {key} setting for {choices(unknown)}. "
                f"It has: {choices(known) or 'none'}."
            )
        patch[key] = flags
    if input_type is not None:
        if "input_type" not in current:
            raise ToolError(f"{block}.{field} is a built-in field, so its type is fixed.")
        if input_type not in INPUT_TYPES:
            raise ToolError(f"No input type {input_type!r}. Types: {choices(INPUT_TYPES)}.")
        patch["input_type"] = input_type
    if options is not None:
        if "options" not in current:
            raise ToolError(f"{block}.{field} is not a choice field, so it has no options.")
        patch["options"] = options
    if not patch:
        raise ToolError("Pass at least one of label, enabled, mandatory, options or input_type.")
    after = deep_merge(current, patch)
    return finish(
        app,
        tool="enrolhq_update_field",
        changes=diff(without_disabled(current), without_disabled(after)),
        apply=apply,
        snapshot={"block": block, "field": field, "settings": current},
        extra={"field": f"{block}.{field}"},
        write=lambda: client.metafields.update_field(block, field, patch),
    )


def update_event_settings(
    app: App,
    add_kinds: list[str] | None,
    changes_in: dict[str, Scalar] | None,
    apply: bool,
    turn_off_kinds: list[str] | None = None,
) -> dict[str, Any]:
    client = app.client
    before = client.event_settings.get()
    kinds = before.get("event_kind_options", [])
    labels = [kind.get("label") for kind in kinds]
    picked = [pick(kinds, label, key="label", what="event kind") for label in turn_off_kinds or []]
    off = {kind["label"] for kind in picked if kind.get("is_enabled")}
    existing = {str(label).strip().lower() for label in labels}
    new: list[str] = []
    for label in add_kinds or []:
        if label.strip().lower() not in existing:
            existing.add(label.strip().lower())
            new.append(label.strip())
    scalars = dict(changes_in or {})
    single_values = sorted(key for key, value in before.items() if is_scalar(value))
    changes: list[dict[str, Any]] = []
    if new:
        changes += change("event_kinds", labels, labels + new)
    for label in sorted(off):
        changes += change(f"event_kind {label!r} enabled", True, False)
    for key, value in scalars.items():
        if key not in single_values or not is_scalar(value):
            raise ToolError(
                f"{key!r} is not a single-value event setting. Settings: {choices(single_values)}."
            )
        changes += change(key, before[key], value)
    if not add_kinds and not scalars and not turn_off_kinds:
        raise ToolError("Pass event kinds to add or turn off, or settings to change.")

    def write() -> None:
        if new:
            client.event_settings.ensure_kinds(new)
        if off:
            current = client.event_settings.get().get("event_kind_options", [])
            client.event_settings.update_fields(
                {
                    "event_kind_options": [
                        {**kind, "is_enabled": False} if kind.get("label") in off else kind
                        for kind in current
                    ]
                }
            )
        if scalars:
            client.event_settings.update_fields(scalars)

    return finish(
        app,
        tool="enrolhq_update_event_settings",
        changes=changes,
        apply=apply,
        snapshot=before,
        write=write,
    )


def register(add: Any, app: App) -> None:
    def enrolhq_update_school_details(
        name: Annotated[str | None, Field(description="The school's name.")] = None,
        timezone: Annotated[
            str | None, Field(description="IANA time zone, such as Pacific/Auckland.")
        ] = None,
        country_code: Annotated[
            str | None, Field(description="Two-letter country code, such as AU or NZ.")
        ] = None,
        other: Annotated[
            dict[str, Scalar] | None,
            Field(
                description="Other single-value school settings to change, keyed as "
                "enrolhq_get_setup lists them under other."
            ),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return update_school_details(app, name, timezone, country_code, other, apply)

    def enrolhq_update_campus(
        changes: Annotated[
            dict[str, Any],
            Field(
                description="The campus values to change, for example "
                '{"telephone": "+6490000000", "residential_address": {"suburb": "Remuera"}}.'
            ),
        ],
        campus: Annotated[
            str | None, Field(description="Campus name. Defaults to the main campus.")
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return update_campus(app, changes, campus, apply)

    def enrolhq_update_branding(
        primary_color: Annotated[
            str | None, Field(description="Main brand colour as #RRGGBB.")
        ] = None,
        secondary_color: Annotated[
            str | None, Field(description="Second brand colour as #RRGGBB.")
        ] = None,
        header_themes: Annotated[
            dict[str, str] | None,
            Field(
                description="Header theme per form type, dark or light. Form types: lead, "
                "enq, evt, eoi, enr, cust."
            ),
        ] = None,
        fonts: Annotated[
            dict[str, str | None] | None,
            Field(
                description="Font library name per slot. Slots: light, regular, medium, bold "
                "(body text weights) and brand (large titles). null clears a slot."
            ),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return update_branding(app, primary_color, secondary_color, header_themes, fonts, apply)

    def enrolhq_update_page_text(
        changes: Annotated[
            dict[str, Any],
            Field(
                description="The wording to change, nested as enrolhq_get_setup shows it, for "
                'example {"enquiry": {"page_header": "Enquire with us"}}.'
            ),
        ],
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return update_page_text(app, changes, apply)

    def enrolhq_update_year_levels(
        levels: Annotated[
            list[YearLevelChange], Field(description="One entry per year level to change.")
        ],
        first_grade_age: Annotated[
            int | None,
            Field(description="Age at which children start the first year level, 4 to 7."),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return update_year_levels(app, levels, first_grade_age, apply)

    def enrolhq_update_field(
        block: Annotated[str, Field(description="The field's block, such as parent.")],
        field: Annotated[str, Field(description="The field's name, such as how_hear.")],
        label: Annotated[str | None, Field(description="New label for the field.")] = None,
        enabled: Annotated[
            dict[str, bool] | None,
            Field(description='Forms the field appears on, for example {"enq": true}.'),
        ] = None,
        mandatory: Annotated[
            dict[str, bool] | None,
            Field(description='Forms where the field is required, for example {"enq": false}.'),
        ] = None,
        options: Annotated[
            list[str] | None,
            Field(description="For a choice field: the complete new list of options."),
        ] = None,
        input_type: Annotated[
            str | None,
            Field(
                description="For a custom field only: INPUT, TEXTAREA, SELECT, MULTISELECT, "
                "CHECKBOX or RADIO. Choose a choice type before giving options."
            ),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return update_field(
            app, block, field, label, enabled, mandatory, options, apply, input_type
        )

    def enrolhq_update_event_settings(
        add_kinds: Annotated[
            list[str] | None,
            Field(description="Event kinds to add, such as School Tour."),
        ] = None,
        changes: Annotated[
            dict[str, Scalar] | None,
            Field(
                description="Single-value event settings to change, keyed as "
                "enrolhq_get_setup shows them for event_settings."
            ),
        ] = None,
        turn_off_kinds: Annotated[
            list[str] | None,
            Field(description="Existing event kinds to switch off, by label."),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return update_event_settings(app, add_kinds, changes, apply, turn_off_kinds)

    add(enrolhq_update_school_details, read_only=False)
    add(enrolhq_update_campus, read_only=False)
    add(enrolhq_update_branding, read_only=False)
    add(enrolhq_update_page_text, read_only=False)
    add(enrolhq_update_year_levels, read_only=False)
    add(enrolhq_update_field, read_only=False)
    add(enrolhq_update_event_settings, read_only=False)
