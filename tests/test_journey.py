import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support import FakeApi, by_field

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.journey import StageChange, update_journey_stages
from enrolhq_mcp.tools.read import get_setup

BATCH = "application-status-settings/batch_update/"


def update(app: App, stages: list[dict] | None = None, order=None, apply: bool = True) -> dict:
    changes = None if stages is None else [StageChange(**stage) for stage in stages]
    return update_journey_stages(app, changes, order, apply)


def test_the_area_lists_stages_in_journey_order(app: App) -> None:
    settings = get_setup(app, "journey_stages", None, None, None, None, False)["settings"]

    assert settings["stages"] == [
        {
            "stage": "Enquiry - Online",
            "enrolhq_name": "Enquiry - Online",
            "enabled": True,
            "can_switch_off": False,
            "shown_to_parents": False,
        },
        {
            "stage": "Waiting Pool",
            "enrolhq_name": "Wait List",
            "enabled": True,
            "can_switch_off": True,
            "shown_to_parents": True,
        },
        {
            "stage": "Community",
            "enrolhq_name": "Community",
            "enabled": False,
            "can_switch_off": True,
            "shown_to_parents": False,
        },
    ]


def test_a_stage_is_renamed_switched_on_and_shown(app: App, api: FakeApi) -> None:
    stages = [
        {"stage": "wait list", "new_name": "Waitlist", "shown_to_parents": False},
        {"stage": "Community", "enabled": True, "shown_to_parents": True},
    ]
    preview = update(app, stages, apply=False)

    assert preview["applied"] is False
    assert api.writes() == []
    assert by_field(preview) == {
        "Waiting Pool: name": ("Waiting Pool", "Waitlist"),
        "Waiting Pool: shown_to_parents": (True, False),
        "Community: enabled": (False, True),
        "Community: shown_to_parents": (False, True),
    }
    assert preview["journey"] == ["Enquiry - Online", "Waitlist", "Community"]
    assert preview["parents_see"] == ["Community"]

    assert update(app, stages)["applied"] is True
    ((method, path, body),) = api.writes()
    assert (method, path) == ("PUT", BATCH)
    assert body == [
        {
            "id": "s0",
            "status_label": "",
            "is_status_enabled": True,
            "is_parent_dashboard_stage_visible": False,
        },
        {
            "id": "s9",
            "status_label": "Waitlist",
            "is_status_enabled": True,
            "is_parent_dashboard_stage_visible": False,
        },
        {
            "id": "s5",
            "status_label": "",
            "is_status_enabled": True,
            "is_parent_dashboard_stage_visible": True,
        },
    ]


def test_order_moves_only_the_stages_named(app: App, api: FakeApi) -> None:
    result = update(app, order=["Community", "Waiting Pool"])

    assert by_field(result) == {
        "Community: position": (3, 2),
        "Waiting Pool: position": (2, 3),
    }
    assert [row["id"] for row in api.writes()[0][2]] == ["s0", "s5", "s9"]
    assert update(app, order=["Community", "Waiting Pool"])["change_count"] == 0


def test_order_uses_the_names_from_before_a_rename(app: App, api: FakeApi) -> None:
    update(
        app,
        [{"stage": "Waiting Pool", "new_name": "Waitlist"}],
        order=["Community", "Waiting Pool"],
    )

    assert [(row["id"], row["status_label"]) for row in api.writes()[0][2]] == [
        ("s0", ""),
        ("s5", ""),
        ("s9", "Waitlist"),
    ]


@pytest.mark.parametrize(
    "stages, order, message",
    [
        ([{"stage": "Enquiry - Online", "enabled": False}], None, "keeps this stage switched on"),
        ([{"stage": "Community", "shown_to_parents": True}], None, "switch the stage on"),
        ([{"stage": "Community", "new_name": "waiting pool"}], None, "already called"),
        ([{"stage": "Community", "new_name": " "}], None, "needs a name"),
        ([{"stage": "Alumni", "enabled": True}], None, "No stage called"),
        ([{"stage": "Community"}, {"stage": "community"}], None, "listed twice"),
        (None, ["Community", "community"], "names a stage twice"),
        (None, None, "Pass stages"),
    ],
)
def test_changes_that_cannot_be_made_are_refused(
    app: App, api: FakeApi, stages: list[dict] | None, order: list[str] | None, message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        update(app, stages, order)
    assert api.writes() == []


def test_saving_needs_the_switch(locked_app: App, api: FakeApi) -> None:
    with pytest.raises(ToolError, match="Saving is switched off"):
        update(locked_app, [{"stage": "Community", "enabled": True}])
    assert api.writes() == []
