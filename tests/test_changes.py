from enrolhq_mcp.api import App
from enrolhq_mcp.changes import change, diff, finish, shorten


def test_diff_names_each_changed_leaf() -> None:
    before = {"a": 1, "b": {"c": "x", "d": [1, 2]}, "gone": True}
    after = {"a": 1, "b": {"c": "y", "d": [1, 2, 3]}, "new": None}

    assert diff(before, after) == [
        {"field": "b.c", "from": "x", "to": "y"},
        {"field": "b.d", "from": [1, 2], "to": [1, 2, 3]},
        {"field": "gone", "from": True, "to": None},
        {"field": "new", "from": None, "to": None},
    ]


def test_long_values_are_shortened() -> None:
    text = "word " * 100
    items = [{"name": f"item {number}"} for number in range(40)]

    assert shorten(text) == f"{text[:200]}... (500 characters)"
    assert shorten(items).endswith("...")
    assert len(shorten(items)) == 303
    assert shorten("short") == "short"
    assert shorten([1, 2]) == [1, 2]


def test_change_is_empty_when_nothing_differs() -> None:
    assert change("name", "A", "A") == []
    assert change("name", "A", "B") == [{"field": "name", "from": "A", "to": "B"}]


def test_a_long_list_of_changes_is_cut_short_but_counted(app: App) -> None:
    changes = [{"field": f"setting_{number}", "from": 0, "to": 1} for number in range(75)]

    result = finish(app, tool="tool", changes=changes, apply=False, write=lambda: None)

    assert result["change_count"] == 75
    assert len(result["changes"]) == 60
    assert result["changes_note"] == "Showing the first 60 of 75 changes."
    assert result["applied"] is False
