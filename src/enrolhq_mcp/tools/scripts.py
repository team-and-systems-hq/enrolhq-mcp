import difflib
import re
from collections.abc import Callable, Iterator
from typing import Annotated, Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api import App
from ..changes import APPLY, change, finish

ADDRESS = re.compile(r"(?:https?:)?//((?:[a-z0-9-]+\.)+[a-z]{2,})(?![a-z0-9.-])", re.IGNORECASE)
RAW_TEXT = re.compile(r"<(script|style|noscript)(?=[\s/>]|$)", re.IGNORECASE)
PIECE = re.compile(r"(?<=[;}>])")
HTML_LIMIT = 200_000
DIFF_LIMIT = 120
LINE_LIMIT = 300
RUNS_ON = (
    "Custom scripts load on every page families see, as soon as they are saved. They do "
    "not load on the staff dashboard or on printed pages."
)
ADDRESSES_NOTE = (
    "addresses lists the web addresses written in the code. Code can also build an "
    "address as it runs, which this cannot see."
)


def addresses(html: str) -> list[str]:
    return sorted({host.lower() for host in ADDRESS.findall(html.replace("\\/", "/"))})


def custom_scripts(app: App) -> dict[str, Any]:
    html = app.client.cms_settings.custom_scripts()
    return {
        "html": html,
        "characters": len(html),
        "addresses": addresses(html),
        "note": f"{RUNS_ON} {ADDRESSES_NOTE}",
    }


def left_open(html: str) -> list[str]:
    opened = []
    position = 0
    while True:
        start = html.find("<", position)
        if start == -1:
            return opened
        if html.startswith("<!--", start):
            end = html.find("-->", start + 4)
            if end == -1:
                return [*opened, "comment (<!--)"]
            position = end + 3
            continue
        tag = RAW_TEXT.match(html, start)
        if tag is None:
            position = start + 1
            continue
        name = tag.group(1).lower()
        head = html.find(">", tag.end())
        close = re.compile(rf"</{name}[\s/>]", re.IGNORECASE).search(html, head + 1)
        if head == -1 or close is None:
            return [*opened, f"<{name}>"]
        position = close.end()


def check_closed(before: str, after: str) -> None:
    problems = left_open(after)
    if problems and problems != left_open(before):
        raise ToolError(
            f"The result would leave a {problems[0]} unclosed, which breaks every page "
            "families see. Nothing was saved."
        )


def check_wrapped(text: str, what: str) -> None:
    stripped = text.strip()
    if stripped and not stripped.startswith("<"):
        raise ToolError(
            f"{what} must be HTML. Wrap style rules in <style> and JavaScript in <script>, "
            "or families would see the code as text at the top of every page."
        )


def pieces(text: str) -> Iterator[str]:
    for line in text.splitlines():
        if len(line) <= LINE_LIMIT:
            yield line
        else:
            yield from (piece for piece in PIECE.split(line) if piece)


def clipped(line: str) -> str:
    if len(line) <= LINE_LIMIT:
        return line
    return f"{line[:LINE_LIMIT]}... ({len(line)} characters)"


def changed_lines(before: str, after: str) -> list[str]:
    diff = difflib.unified_diff(list(pieces(before)), list(pieces(after)), lineterm="", n=1)
    return [clipped(line) for line in list(diff)[2:]]


def joined(lines: list[str], sign: str) -> str | None:
    kept = [line[1:] for line in lines if line.startswith(sign)]
    return "\n".join(kept) if kept else None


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
        check_wrapped(snippet, "add")
        if snippet.strip() in current:
            raise ToolError("That is already in the custom scripts.")
        after = f"{current.rstrip()}\n{snippet}" if current.strip() else snippet
    elif replace_text is not None:
        if not replace_text:
            raise ToolError("replace_text is empty.")
        after = replaced(current, replace_text, with_text or "")
    else:
        check_wrapped(html or "", "html")
        after = html or ""
    after = after.rstrip("\n")
    if len(after) > HTML_LIMIT:
        raise ToolError(f"Keep custom scripts under {HTML_LIMIT} characters.")
    before = current.rstrip("\n")
    check_closed(before, after)
    diff = changed_lines(before, after)
    was, now = addresses(before), addresses(after)
    extra: dict[str, Any] = {
        "diff": diff[:DIFF_LIMIT],
        "characters": {"from": len(before), "to": len(after)},
        "addresses": now,
        "addresses_note": ADDRESSES_NOTE,
        "runs_on": RUNS_ON,
    }
    if len(diff) > DIFF_LIMIT:
        extra["diff_note"] = f"Showing the first {DIFF_LIMIT} of {len(diff)} changed lines."
    if set(now) - set(was):
        extra["new_addresses"] = sorted(set(now) - set(was))
    rows = change("custom_scripts", joined(diff, "-"), joined(diff, "+"))
    if after != before and not rows:
        rows = [{"field": "custom_scripts", "from": "the same lines", "to": "in a new order"}]
    return finish(
        app,
        tool="enrolhq_save_custom_scripts",
        changes=rows,
        apply=apply,
        snapshot={"before": current, "after": after},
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
