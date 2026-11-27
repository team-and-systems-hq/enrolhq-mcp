import difflib
import re
from collections.abc import Callable
from typing import Annotated, Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api import App
from ..changes import APPLY, finish

SOURCE = re.compile(r"""(?:src|href)\s*=\s*["']?\s*(?:https?:)?//([^/"'\s>]+)""", re.IGNORECASE)
PAIRED = ("script", "style")
HTML_LIMIT = 200_000
DIFF_LIMIT = 120
RUNS_ON = (
    "Custom scripts load on every page families see, as soon as they are saved. They do "
    "not load on the staff dashboard or on printed pages."
)


def sources(html: str) -> list[str]:
    return sorted({host.lower() for host in SOURCE.findall(html)})


def custom_scripts(app: App) -> dict[str, Any]:
    html = app.client.cms_settings.custom_scripts()
    return {
        "html": html,
        "characters": len(html),
        "loads_from": sources(html),
        "note": RUNS_ON,
    }


def check_pairs(html: str) -> None:
    lowered = html.lower()
    for tag in PAIRED:
        opened = len(re.findall(rf"<{tag}[\s>]", lowered))
        closed = lowered.count(f"</{tag}>")
        if opened != closed:
            raise ToolError(
                f"The result would have {opened} <{tag}> and {closed} </{tag}>. An unclosed "
                f"{tag} breaks every page, so nothing was saved."
            )


def changed_lines(before: str, after: str) -> list[str]:
    lines = [
        line
        for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=1)
        if not line.startswith(("---", "+++"))
    ]
    if len(lines) > DIFF_LIMIT:
        return [*lines[:DIFF_LIMIT], f"... {len(lines) - DIFF_LIMIT} more lines"]
    return lines


def replaced(current: str, find: str, text: str) -> str:
    count = current.count(find)
    if count == 0:
        raise ToolError(
            "replace_text is not in the custom scripts. Read the custom_scripts area and "
            "copy the text exactly, including spacing."
        )
    if count > 1:
        raise ToolError(
            f"replace_text appears {count} times. Include more of the text around it so it "
            "matches one place."
        )
    return current.replace(find, text)


def save_custom_scripts(
    app: App,
    add: str | None,
    replace_text: str | None,
    with_text: str | None,
    html: str | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    modes = [value is not None for value in (add, replace_text, html)]
    if sum(modes) != 1:
        raise ToolError("Pass one of add, replace_text or html.")
    if (with_text is not None) != (replace_text is not None):
        raise ToolError("replace_text and with_text go together. An empty with_text removes.")
    current = client.cms_settings.custom_scripts()
    if add is not None:
        snippet = add.strip("\n")
        if not snippet.strip():
            raise ToolError("add is empty.")
        if snippet.strip() in current:
            raise ToolError("That is already in the custom scripts.")
        after = f"{current.rstrip()}\n{snippet}" if current.strip() else snippet
    elif replace_text is not None:
        if not replace_text:
            raise ToolError("replace_text is empty.")
        after = replaced(current, replace_text, with_text or "")
    else:
        after = html or ""
    after = after.rstrip("\n")
    if len(after) > HTML_LIMIT:
        raise ToolError(f"Keep custom scripts under {HTML_LIMIT} characters.")
    check_pairs(after)
    before = current.rstrip("\n")
    changes = []
    if after != before:
        changes.append(
            {
                "field": "custom_scripts",
                "from": f"{len(before)} characters",
                "to": f"{len(after)} characters",
            }
        )
    was, now = sources(before), sources(after)
    extra: dict[str, Any] = {
        "diff": changed_lines(before, after),
        "loads_from": now,
        "runs_on": RUNS_ON,
    }
    if set(now) - set(was):
        extra["new_sources"] = sorted(set(now) - set(was))
    return finish(
        app,
        tool="enrolhq_save_custom_scripts",
        changes=changes,
        apply=apply,
        snapshot={"page_head_html": current},
        extra=extra,
        write=lambda: client.cms_settings.set_custom_scripts(after),
    )


def register(add_tool: Callable[..., None], app: App) -> None:
    def enrolhq_save_custom_scripts(
        add: Annotated[
            str | None,
            Field(
                description="HTML to add after what is already there, such as a <style> "
                "block or a tracking <script>. Refused if it is already present."
            ),
        ] = None,
        replace_text: Annotated[
            str | None,
            Field(
                description="Text that appears exactly once in the current custom scripts, "
                "to be replaced by with_text."
            ),
        ] = None,
        with_text: Annotated[
            str | None,
            Field(description="What replace_text becomes. An empty string removes it."),
        ] = None,
        html: Annotated[
            str | None,
            Field(
                description="The whole of the custom scripts, replacing everything. Use "
                "add or replace_text unless the person wants it all rewritten."
            ),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return save_custom_scripts(app, add, replace_text, with_text, html, apply)

    add_tool(enrolhq_save_custom_scripts, read_only=False)
