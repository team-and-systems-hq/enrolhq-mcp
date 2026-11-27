import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support import FakeApi, by_field

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.read import get_setup
from enrolhq_mcp.tools.scripts import save_custom_scripts

PATH = "extra-frontend-code/"
STYLE = "<style>\n/* brand */\n.btn { border-radius: 0; }\n</style>"
TAG = '<script async src="https://www.googletagmanager.com/gtag/js?id=G-OLD"></script>'
PIXEL = '<script src="//connect.facebook.net/en_US/fbevents.js"></script>'


def save(app: App, apply: bool = True, **options: str) -> dict:
    arguments = {"add": None, "replace_text": None, "with_text": None, "html": None, **options}
    return save_custom_scripts(app, apply=apply, **arguments)


def test_the_area_returns_the_html_and_where_it_loads_from(app: App) -> None:
    view = get_setup(app, "custom_scripts", None, None, None, None, False)["settings"]

    assert view["html"] == f"{STYLE}\n{TAG}"
    assert view["characters"] == len(view["html"])
    assert view["loads_from"] == ["www.googletagmanager.com"]
    assert "every page families see" in view["note"]


def test_adding_keeps_what_is_there(app: App, api: FakeApi) -> None:
    preview = save(app, apply=False, add=f"\n{PIXEL}\n")

    assert api.writes() == []
    before, after = f"{STYLE}\n{TAG}", f"{STYLE}\n{TAG}\n{PIXEL}"
    assert by_field(preview) == {
        "custom_scripts": (f"{len(before)} characters", f"{len(after)} characters")
    }
    assert preview["diff"] == [
        "@@ -5 +5,2 @@",
        f" {TAG}",
        f"+{PIXEL}",
    ]
    assert preview["new_sources"] == ["connect.facebook.net"]
    assert preview["loads_from"] == ["connect.facebook.net", "www.googletagmanager.com"]

    save(app, add=PIXEL)

    assert api.writes() == [("PATCH", PATH, {"page_head_html": f"{STYLE}\n{TAG}\n{PIXEL}"})]
    with pytest.raises(ToolError, match="already in the custom scripts"):
        save(app, add=PIXEL)


def test_one_exact_piece_is_changed_or_removed(app: App, api: FakeApi) -> None:
    changed = save(app, replace_text="G-OLD", with_text="G-NEW")

    assert changed["diff"][-2:] == [f"-{TAG}", f"+{TAG.replace('G-OLD', 'G-NEW')}"]
    assert "new_sources" not in changed

    save(app, replace_text=f"\n{TAG.replace('G-OLD', 'G-NEW')}", with_text="")

    assert api.writes()[-1] == ("PATCH", PATH, {"page_head_html": STYLE})


def test_everything_can_be_replaced_and_the_old_version_is_kept(app: App, api: FakeApi) -> None:
    result = save(app, html="<style>.btn { border-radius: 4px; }</style>\n")

    assert result["applied"] is True
    assert api.writes() == [
        ("PATCH", PATH, {"page_head_html": "<style>.btn { border-radius: 4px; }</style>"})
    ]
    entry = json.loads((app.settings.data_dir / "changes.jsonl").read_text().splitlines()[-1])
    snapshots = app.settings.data_dir / "snapshots" / app.host
    kept = json.loads((snapshots / entry["snapshot"]).read_text())
    assert kept == {"page_head_html": f"{STYLE}\n{TAG}"}
    assert save(app, html="<style>.btn { border-radius: 4px; }</style>")["change_count"] == 0


@pytest.mark.parametrize(
    "options, message",
    [
        ({}, "one of add, replace_text or html"),
        ({"add": "<style></style>", "html": ""}, "one of add, replace_text or html"),
        ({"replace_text": "G-OLD"}, "go together"),
        ({"add": "x", "with_text": "y"}, "go together"),
        ({"add": " \n"}, "add is empty"),
        ({"replace_text": "G-MISSING", "with_text": "G-NEW"}, "is not in the custom scripts"),
        ({"replace_text": "style", "with_text": "STYLE"}, "appears 2 times"),
        ({"add": "<script>ga('send')"}, "2 <script> and 1 </script>"),
        ({"replace_text": "</style>", "with_text": ""}, "1 <style> and 0 </style>"),
        ({"html": "x" * 200_001}, "under 200000 characters"),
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
