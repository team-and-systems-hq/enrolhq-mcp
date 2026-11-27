import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support import FakeApi, by_field

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.read import get_setup
from enrolhq_mcp.tools.scripts import addresses, changed_lines, left_open, save_custom_scripts

PATH = "extra-frontend-code/"
STYLE = "<style>\n/* brand */\n.btn { border-radius: 0; }\n</style>"
TAG = '<script async src="https://www.googletagmanager.com/gtag/js?id=G-OLD"></script>'
PIXEL = '<script src="//connect.facebook.net/en_US/fbevents.js"></script>'
LEGACY = "<script>window.jQuery || document.write('<script src=\"a.js\"><\\/script>')</script>"


def save(app: App, apply: bool = True, **options: str) -> dict:
    arguments = {"add": None, "replace_text": None, "with_text": None, "html": None, **options}
    return save_custom_scripts(app, apply=apply, **arguments)


def test_the_area_returns_the_html_and_the_addresses_in_it(app: App) -> None:
    view = get_setup(app, "custom_scripts", None, None, None, None, False)["settings"]

    assert view["html"] == f"{STYLE}\n{TAG}"
    assert view["characters"] == len(view["html"])
    assert view["addresses"] == ["www.googletagmanager.com"]
    assert "every page families see" in view["note"]


def test_adding_keeps_what_is_there(app: App, api: FakeApi) -> None:
    preview = save(app, apply=False, add=f"\n{PIXEL}\n")

    assert api.writes() == []
    assert by_field(preview) == {"custom_scripts": (None, PIXEL)}
    assert preview["diff"] == ["@@ -5 +5,2 @@", f" {TAG}", f"+{PIXEL}"]
    assert preview["characters"] == {
        "from": len(f"{STYLE}\n{TAG}"),
        "to": len(f"{STYLE}\n{TAG}\n{PIXEL}"),
    }
    assert preview["new_addresses"] == ["connect.facebook.net"]
    assert preview["addresses"] == ["connect.facebook.net", "www.googletagmanager.com"]

    save(app, add=PIXEL)

    assert api.writes() == [("PATCH", PATH, {"page_head_html": f"{STYLE}\n{TAG}\n{PIXEL}"})]
    with pytest.raises(ToolError, match="already in the custom scripts"):
        save(app, add=PIXEL)


def test_one_exact_piece_is_changed_or_removed(app: App, api: FakeApi) -> None:
    newer = TAG.replace("G-OLD", "G-NEW")
    changed = save(app, replace_text="G-OLD", with_text="G-NEW")

    assert by_field(changed) == {"custom_scripts": (TAG, newer)}
    assert changed["diff"][-2:] == [f"-{TAG}", f"+{newer}"]
    assert "new_addresses" not in changed

    removed = save(app, replace_text=f"\n{newer}", with_text="")

    assert by_field(removed) == {"custom_scripts": (newer, None)}
    assert api.writes()[-1] == ("PATCH", PATH, {"page_head_html": STYLE})


def test_everything_can_be_replaced_and_both_versions_are_kept(app: App, api: FakeApi) -> None:
    result = save(app, html="<style>.btn { border-radius: 4px; }</style>\n")

    assert result["applied"] is True
    assert api.writes() == [
        ("PATCH", PATH, {"page_head_html": "<style>.btn { border-radius: 4px; }</style>"})
    ]
    entry = json.loads((app.settings.data_dir / "changes.jsonl").read_text().splitlines()[-1])
    snapshots = app.settings.data_dir / "snapshots" / app.host
    assert entry["changes"][0]["to"] == "<style>.btn { border-radius: 4px; }</style>"
    assert json.loads((snapshots / entry["snapshot"]).read_text()) == {
        "before": f"{STYLE}\n{TAG}",
        "after": "<style>.btn { border-radius: 4px; }</style>",
    }
    assert save(app, html="<style>.btn { border-radius: 4px; }</style>")["change_count"] == 0


def test_lines_that_start_with_dashes_or_pluses_show_in_the_diff() -> None:
    before = "<style>\n:root {\n--brand: #123;\n}\n</style>\n<!--\nold\n-->"
    after = "<style>\n:root {\n++i;\n}\n</style>"

    assert changed_lines(before, after) == [
        "@@ -2,7 +2,4 @@",
        " :root {",
        "---brand: #123;",
        "+++i;",
        " }",
        " </style>",
        "-<!--",
        "-old",
        "--->",
    ]


def test_moving_a_line_counts_as_a_change(app: App, api: FakeApi) -> None:
    result = save(app, html=f"{TAG}\n{STYLE}")

    assert result["applied"] is True
    assert result["change_count"] == 1


def test_a_long_line_is_shown_around_the_change_only() -> None:
    line = "".join(f"var v{index}={index};" for index in range(4000))
    before = f"<script>{line}</script>"
    after = before.replace("var v2000=2000;", "var v2000=1;")

    assert changed_lines(before, after) == [
        "@@ -2001,3 +2001,3 @@",
        " var v1999=1999;",
        "-var v2000=2000;",
        "+var v2000=1;",
        " var v2001=2001;",
    ]
    assert len(changed_lines("", "<style>" + "a" * 5000 + "</style>")[1]) < 340


@pytest.mark.parametrize(
    "html",
    [
        LEGACY,
        "<!-- <script> removed -->\n<style>a{}</style>",
        "<script>var x = 1;</script >",
        "<script>var tag = '<style>';</script>",
        "<noscript><img src='//px.example.com/a.gif'></noscript>",
        "",
    ],
)
def test_valid_html_is_not_mistaken_for_unclosed(html: str) -> None:
    assert left_open(html) == []


@pytest.mark.parametrize(
    "html, what",
    [
        ("<script>ga('send')", "<script>"),
        ("<style>.a{}", "<style>"),
        ("<!-- Google Tag Manager", "comment (<!--)"),
        ("<noscript><img src='a.gif'>", "<noscript>"),
        ("<style>a{}</style>\n<script", "<script>"),
    ],
)
def test_anything_left_open_is_found(html: str, what: str) -> None:
    assert left_open(html) == [what]


def test_existing_scripts_with_escaped_tags_can_still_be_changed(app: App, api: FakeApi) -> None:
    api.store[PATH]["page_head_html"] = LEGACY

    save(app, add="<style>.btn { border-radius: 0; }</style>")

    assert api.writes()[-1][2]["page_head_html"].startswith(LEGACY)


def test_a_block_that_is_already_broken_can_be_repaired(app: App, api: FakeApi) -> None:
    api.store[PATH]["page_head_html"] = "<style>.a{}</style>\n<!-- old pixel"

    with pytest.raises(ToolError, match="leave a <script> unclosed"):
        save(app, replace_text="<!-- old pixel", with_text="<script>x()")

    save(app, replace_text="\n<!-- old pixel", with_text="")

    assert api.writes() == [("PATCH", PATH, {"page_head_html": "<style>.a{}</style>"})]


def test_addresses_are_found_wherever_they_are_written() -> None:
    code = (
        "<script>!function(f,b,e,v){}(window, document,'script',"
        "'https://connect.facebook.net/en_US/fbevents.js');"
        "fetch('https://collect.example.org/x'); var a = \"https:\\/\\/cdn.example.io\\/a.js\";"
        "// a note about maths: 4 // 2\n</script>"
        "<style>@import url('https://fonts.googleapis.com/css2?family=X');"
        ".a { background: url(//img.example.net/a.png); }</style>"
    )

    assert addresses(code) == [
        "cdn.example.io",
        "collect.example.org",
        "connect.facebook.net",
        "fonts.googleapis.com",
        "img.example.net",
    ]


@pytest.mark.parametrize(
    "options, message",
    [
        ({}, "one of add, replace_text or html"),
        ({"add": "<style></style>", "html": ""}, "one of add, replace_text or html"),
        ({"replace_text": "G-OLD"}, "go together"),
        ({"add": "<b>x</b>", "with_text": "y"}, "go together"),
        ({"add": " \n"}, "add is empty"),
        ({"add": ".btn { border-radius: 0 }"}, "add must be HTML"),
        ({"html": "console.log('hi')"}, "html must be HTML"),
        ({"replace_text": "G-MISSING", "with_text": "G-NEW"}, "is not in the custom scripts"),
        ({"replace_text": "style", "with_text": "STYLE"}, "appears 2 times"),
        ({"add": "<script>ga('send')"}, "leave a <script> unclosed"),
        ({"add": "<!-- Google Tag Manager"}, r"leave a comment \(<!--\) unclosed"),
        ({"replace_text": "</style>", "with_text": ""}, "leave a <style> unclosed"),
        ({"html": "<style>" + "x" * 200_001 + "</style>"}, "under 200000 characters"),
    ],
)
def test_changes_that_would_break_pages_are_refused(
    app: App, api: FakeApi, options: dict, message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        save(app, **options)
    assert api.writes() == []


def test_saving_needs_the_switch(locked_app: App, api: FakeApi) -> None:
    with pytest.raises(ToolError, match="Saving is switched off"):
        save(locked_app, add=PIXEL)
    assert api.writes() == []
