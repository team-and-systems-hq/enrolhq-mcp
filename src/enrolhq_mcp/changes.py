import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from .api import App

MISSING = object()
TEXT_LIMIT = 200
JSON_LIMIT = 300
CHANGE_LIMIT = 60
EMPTY = (None, [], "")

APPLY = Annotated[
    bool,
    Field(description="False returns a preview and saves nothing. True saves the change."),
]

PREVIEW_NOTE = "Preview only. Nothing was saved. Call again with apply=true to save."
UNCHANGED_NOTE = "Nothing to change: EnrolHQ already has these values."
SAVING_OFF = (
    "Saving is switched off for this connection, so this stays a preview. To allow changes "
    "on this school, set ENROLHQ_MCP_ALLOW_APPLY=yes in the server's settings and restart it."
)


def shorten(value: Any) -> Any:
    if value is MISSING:
        return None
    if isinstance(value, str):
        if len(value) <= TEXT_LIMIT:
            return value
        return f"{value[:TEXT_LIMIT]}... ({len(value)} characters)"
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        if len(text) <= JSON_LIMIT:
            return value
        return f"{text[:JSON_LIMIT]}..."
    return value


def diff(before: Any, after: Any, path: str = "") -> list[dict[str, Any]]:
    if isinstance(before, dict) and isinstance(after, dict):
        rows: list[dict[str, Any]] = []
        for key in sorted(set(before) | set(after), key=str):
            rows += diff(
                before.get(key, MISSING),
                after.get(key, MISSING),
                f"{path}.{key}" if path else str(key),
            )
        return rows
    if before is not MISSING and after is not MISSING and before == after:
        return []
    return [{"field": path, "from": shorten(before), "to": shorten(after)}]


def change(field: str, before: Any, after: Any) -> list[dict[str, Any]]:
    if before == after:
        return []
    return [{"field": field, "from": shorten(before), "to": shorten(after)}]


def created(view: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for key, value in view.items():
        if value not in EMPTY:
            rows += change(key, None, value)
    return rows


def record(
    app: App,
    tool: str,
    changes: list[dict[str, Any]],
    snapshot: Any,
    partial: str | None = None,
) -> None:
    stamp = datetime.now(UTC)
    directory = app.settings.data_dir
    snapshots = directory / "snapshots" / app.host
    snapshots.mkdir(parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    name = f"{stamp:%Y%m%dT%H%M%S%f}-{tool}.json"
    if snapshot is not None:
        with open(snapshots / name, "w", encoding="utf-8") as handle:
            json.dump(snapshot, handle, ensure_ascii=False, default=str)
    entry = {
        "at": stamp.isoformat(timespec="seconds"),
        "school": app.host,
        "tool": tool,
        "changes": changes,
        "snapshot": name if snapshot is not None else None,
    }
    if partial is not None:
        entry["partial"] = partial
    with open(directory / "changes.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


def finish(
    app: App,
    *,
    tool: str,
    changes: list[dict[str, Any]],
    apply: bool,
    write: Callable[[], Any] | list[Callable[[], Any]],
    snapshot: Any = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "school": app.host,
        "change_count": len(changes),
        "changes": changes[:CHANGE_LIMIT],
        **(extra or {}),
    }
    if len(changes) > CHANGE_LIMIT:
        result["changes_note"] = f"Showing the first {CHANGE_LIMIT} of {len(changes)} changes."
    if not changes:
        return {**result, "applied": False, "note": UNCHANGED_NOTE}
    if not apply:
        return {**result, "applied": False, "note": PREVIEW_NOTE}
    if not app.settings.allow_apply:
        raise ToolError(SAVING_OFF)
    steps = write if isinstance(write, list) else [write]
    done = 0
    try:
        for step in steps:
            step()
            done += 1
    except Exception as exc:
        if done == 0:
            raise
        saved = f"{done} of {len(steps)} steps"
        record(app, tool, changes, snapshot, partial=saved)
        reason = getattr(exc, "detail", None) or exc
        raise ToolError(
            f"Only part of this change was saved: {saved} went through before the next one "
            f"failed ({reason}). Read the area again to see what is saved now."
        ) from exc
    record(app, tool, changes, snapshot)
    return {**result, "applied": True, "note": "Saved to EnrolHQ."}
