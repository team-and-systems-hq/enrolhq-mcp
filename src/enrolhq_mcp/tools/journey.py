from collections.abc import Callable
from typing import Annotated, Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from ..api import App, choices
from ..changes import APPLY, change, finish
from .names import same

NAME_LIMIT = 128


class StageChange(BaseModel):
    stage: str = Field(
        description="The stage's current name, or EnrolHQ's own name for it, as the "
        "journey_stages area lists them."
    )
    new_name: str | None = Field(default=None, description="Rename the stage to this.")
    enabled: bool | None = Field(
        default=None,
        description="Switch the stage on or off. Only stages with can_switch_off can change.",
    )
    shown_to_parents: bool | None = Field(
        default=None,
        description="True shows the stage to parents as a step of their journey.",
    )


def stage_name(row: dict[str, Any]) -> str:
    return str(row.get("status_label") or row.get("default_status_label"))


def stage_view(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "stage": stage_name(row),
        "enrolhq_name": row.get("default_status_label"),
        "enabled": bool(row.get("is_status_enabled")),
        "can_switch_off": bool(row.get("is_status_enabled_editable")),
        "shown_to_parents": bool(row.get("is_parent_dashboard_stage_visible")),
    }


def journey_stages(app: App) -> dict[str, Any]:
    rows = app.client.application_status_settings.list()
    return {
        "stages": [stage_view(row) for row in rows],
        "note": "Stages are listed in journey order. Parents see the enabled stages "
        "marked shown_to_parents, in this order.",
    }


def find_stage(rows: list[dict[str, Any]], wanted: str) -> dict[str, Any]:
    own = [row for row in rows if wanted.strip() and same(wanted, row.get("status_label"))]
    if len(own) > 1:
        raise ToolError(
            f"{len(own)} stages are called {wanted!r}. Use EnrolHQ's own name for the one "
            f"you mean: {choices(row.get('default_status_label') for row in own)}."
        )
    if own:
        return own[0]
    for row in rows:
        if wanted.strip() and same(wanted, row.get("default_status_label")):
            return row
    raise ToolError(
        f"No stage called {wanted!r}. Stages: {choices(stage_name(row) for row in rows)}."
    )


def reorder(rows: list[dict[str, Any]], wanted: list[Any]) -> list[dict[str, Any]]:
    if len(set(wanted)) != len(wanted):
        raise ToolError("order names a stage twice.")
    by_id = {row["id"]: row for row in rows}
    places = [index for index, row in enumerate(rows) if row["id"] in set(wanted)]
    result = list(rows)
    for index, stage_id in zip(places, wanted, strict=True):
        result[index] = by_id[stage_id]
    return result


def changed_stage(row: dict[str, Any], item: StageChange) -> dict[str, Any]:
    after = dict(row)
    label = stage_name(row)
    if item.new_name is not None:
        name = item.new_name.strip()
        if not name:
            raise ToolError(
                f"{label}: a stage needs a name. To go back to EnrolHQ's name, pass "
                f"{row.get('default_status_label')!r}."
            )
        if len(name) > NAME_LIMIT:
            raise ToolError(f"{label}: keep the name to {NAME_LIMIT} characters.")
        after["status_label"] = name
    if item.enabled is not None and item.enabled != bool(row.get("is_status_enabled")):
        if not row.get("is_status_enabled_editable"):
            state = "on" if row.get("is_status_enabled") else "off"
            raise ToolError(f"{label}: EnrolHQ keeps this stage switched {state}.")
        after["is_status_enabled"] = item.enabled
    if item.shown_to_parents is not None:
        after["is_parent_dashboard_stage_visible"] = item.shown_to_parents
    if item.shown_to_parents and not after.get("is_status_enabled"):
        raise ToolError(f"{label}: switch the stage on before showing it to parents.")
    return after


def update_journey_stages(
    app: App, stages: list[StageChange] | None, order: list[str] | None, apply: bool
) -> dict[str, Any]:
    client = app.client
    before = client.application_status_settings.list()
    if not stages and not order:
        raise ToolError("Pass stages to change, an order, or both.")
    after_by_id: dict[Any, dict[str, Any]] = {}
    for item in stages or []:
        row = find_stage(before, item.stage)
        if row["id"] in after_by_id:
            raise ToolError(f"{stage_name(row)} is listed twice in stages.")
        after_by_id[row["id"]] = changed_stage(row, item)
    after = [after_by_id.get(row["id"], row) for row in before]
    for row in before:
        renamed = after_by_id.get(row["id"])
        if renamed is None or same(stage_name(renamed), stage_name(row)):
            continue
        if any(
            other["id"] != row["id"] and same(stage_name(other), stage_name(renamed))
            for other in after
        ):
            raise ToolError(f"Another stage is already called {stage_name(renamed)!r}.")
    final = reorder(after, [find_stage(before, name)["id"] for name in order or []])
    old_names = {row["id"]: stage_name(row) for row in before}
    old_place = {row["id"]: index for index, row in enumerate(before, 1)}
    old_by_id = {row["id"]: stage_view(row) for row in before}
    changes: list[dict[str, Any]] = []
    for place, row in enumerate(final, 1):
        label = old_names[row["id"]]
        was, now = old_by_id[row["id"]], stage_view(row)
        changes += change(f"{label}: name", was["stage"], now["stage"])
        changes += change(f"{label}: enabled", was["enabled"], now["enabled"])
        changes += change(
            f"{label}: shown_to_parents", was["shown_to_parents"], now["shown_to_parents"]
        )
        changes += change(f"{label}: position", old_place[row["id"]], place)
    return finish(
        app,
        tool="enrolhq_update_journey_stages",
        changes=changes,
        apply=apply,
        snapshot=before,
        extra={
            "journey": [stage_name(row) for row in final if row.get("is_status_enabled")],
            "parents_see": [
                stage_name(row)
                for row in final
                if row.get("is_status_enabled") and row.get("is_parent_dashboard_stage_visible")
            ],
        },
        write=lambda: client.application_status_settings.update(final),
    )


def register(add: Callable[..., None], app: App) -> None:
    def enrolhq_update_journey_stages(
        stages: Annotated[
            list[StageChange] | None,
            Field(description="The stages to rename, switch on or off, or show to parents."),
        ] = None,
        order: Annotated[
            list[str] | None,
            Field(
                description="Stage names in the order wanted. Only the stages named are "
                "rearranged, among the places they hold now, so list every stage from the "
                "first one that moves to the last. Names are the ones in use before this call."
            ),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return update_journey_stages(app, stages, order, apply)

    add(enrolhq_update_journey_stages, read_only=False)
