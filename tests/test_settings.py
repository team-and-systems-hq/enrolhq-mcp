import json
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support import HOST, FakeApi, by_field

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.settings import (
    YearLevelChange,
    update_branding,
    update_campus,
    update_event_settings,
    update_field,
    update_page_text,
    update_school_details,
    update_year_levels,
)


def test_a_preview_saves_nothing(app: App, api: FakeApi, tmp_path: Path) -> None:
    result = update_school_details(app, "Example College", None, None, None, False)

    assert result["school"] == HOST
    assert result["applied"] is False
    assert result["note"].startswith("Preview only")
    assert by_field(result) == {"name": ("Example Grammar", "Example College")}
    assert api.writes() == []
    assert not (tmp_path / "changes.jsonl").exists()


def test_applying_saves_and_keeps_a_record(app: App, api: FakeApi, tmp_path: Path) -> None:
    result = update_school_details(
        app,
        "Example College",
        "Pacific/Auckland",
        "nz",
        {"business_number_abbreviation": "NZBN"},
        True,
    )

    method, path, body = api.writes()[0]
    entry = json.loads((tmp_path / "changes.jsonl").read_text().splitlines()[0])
    snapshot = json.loads((tmp_path / "snapshots" / HOST / entry["snapshot"]).read_text())
    assert result["applied"] is True
    assert by_field(result) == {
        "name": ("Example Grammar", "Example College"),
        "timezone": ("Australia/Sydney", "Pacific/Auckland"),
        "country_code": ("AU", "NZ"),
        "business_number_abbreviation": ("ABN", "NZBN"),
    }
    assert (method, path) == ("PUT", "school/")
    assert body["name"] == "Example College"
    assert body["business_number_abbreviation"] == "NZBN"
    assert body["school"] == {
        "tzname": "Pacific/Auckland",
        "cors": [],
        "country": {"alpha_2_code": "NZ"},
    }
    assert body["attendance_types"] == [{"id": "a1", "name": "Day"}]
    assert entry["tool"] == "enrolhq_update_school_details"
    assert entry["school"] == HOST
    assert entry["changes"] == result["changes"]
    assert snapshot["name"] == "Example Grammar"


def test_applying_is_refused_while_saving_is_off(locked_app: App, api: FakeApi) -> None:
    with pytest.raises(ToolError, match="Saving is switched off"):
        update_school_details(locked_app, "Example College", None, None, None, True)

    assert api.writes() == []


def test_an_unchanged_value_is_not_saved(app: App, api: FakeApi) -> None:
    result = update_school_details(app, "Example Grammar", None, None, None, True)

    assert result["applied"] is False
    assert result["changes"] == []
    assert result["note"].startswith("Nothing to change")
    assert api.writes() == []


def test_school_details_refuses_lists_and_unknown_settings(app: App) -> None:
    with pytest.raises(ToolError, match="'attendance_types' is not a single-value school setting"):
        update_school_details(app, None, None, None, {"attendance_types": "Day"}, False)
    with pytest.raises(ToolError, match="Settings: business_number_abbreviation"):
        update_school_details(app, None, None, None, {"motto": "Onward"}, False)
    with pytest.raises(ToolError, match="Pass at least one value"):
        update_school_details(app, None, None, None, None, False)


def test_campus_changes_merge_into_the_named_campus(app: App, api: FakeApi) -> None:
    changes = {
        "telephone": "+6490000000",
        "residential_address": {"suburb": "Remuera", "country": {"alpha_2_code": "NZ"}},
    }

    result = update_campus(app, changes, "junior campus", True)

    method, path, body = api.writes()[0]
    assert result["campus"] == "Junior Campus"
    assert by_field(result) == {
        "telephone": ("+61291111111", "+6490000000"),
        "residential_address.suburb": ("Turramurra", "Remuera"),
        "residential_address.country": ("AU", "NZ"),
    }
    assert (method, path) == ("PUT", "school-campuses/c2/")
    assert body["cms_images"] == {}
    assert body["email"] == "junior@example.edu.au"
    assert body["residential_address"]["country"] == {"alpha_2_code": "NZ"}
    assert body["residential_address"]["state"] == "NSW"


def test_campus_refuses_images_and_unknown_keys(app: App) -> None:
    with pytest.raises(ToolError, match="images are set with enrolhq_set_campus_images"):
        update_campus(app, {"cms_images": {"favicon": "x"}}, None, False)
    with pytest.raises(ToolError, match="No campus setting called 'phone'. Available here: "):
        update_campus(app, {"phone": "1"}, None, False)
    with pytest.raises(ToolError, match="No campus called 'North'. Choices: Junior Campus, Senior"):
        update_campus(app, {"telephone": "1"}, "North", False)


def test_branding_sets_colours_themes_and_fonts_by_name(app: App, api: FakeApi) -> None:
    result = update_branding(
        app, "#0B2341", None, {"enq": "light"}, {"brand": "playfair display", "regular": None}, True
    )

    bodies = [body for _, _, body in api.writes()]
    assert by_field(result) == {
        "primary_color": ("#112233", "#0B2341"),
        "header_themes.enq": ("dark", "light"),
        "fonts.brand": (None, "Playfair Display"),
        "fonts.regular": ("DINOT Regular", None),
    }
    assert bodies[0]["palette"] == {"primary_color": "#0B2341", "secondary_color": "#445566"}
    assert bodies[1]["form_header_themes"]["enq"] == "light"
    assert bodies[1]["form_header_themes"]["eoi"] == "dark"
    assert bodies[2]["fonts"]["brand"] == "f2"
    assert bodies[2]["fonts"]["regular"] is None


def test_branding_checks_values_before_anything_is_sent(app: App, api: FakeApi) -> None:
    with pytest.raises(ToolError, match="secondary_color must look like #0B2341"):
        update_branding(app, None, "445566", None, None, True)
    with pytest.raises(ToolError, match="No form type 'enquiry'. Form types: "):
        update_branding(app, None, None, {"enquiry": "dark"}, None, True)
    with pytest.raises(ToolError, match="must be dark or light"):
        update_branding(app, None, None, {"enq": "grey"}, None, True)
    with pytest.raises(ToolError, match="No font called 'Roboto' in the font library"):
        update_branding(app, None, None, None, {"brand": "Roboto"}, True)
    with pytest.raises(ToolError, match="No font slot 'heading'"):
        update_branding(app, None, None, None, {"heading": "DINOT Regular"}, True)

    assert api.writes() == []


def test_page_text_changes_only_the_keys_passed(app: App, api: FakeApi) -> None:
    result = update_page_text(
        app, {"school_level_label": "Grade", "enquiry": {"page_header": "Enquire with us"}}, True
    )

    method, path, body = api.writes()[0]
    assert by_field(result) == {
        "school_level_label": ("Year", "Grade"),
        "enquiry.page_header": ("Enquire", "Enquire with us"),
    }
    assert (method, path) == ("PUT", "cms-settings/")
    assert body["enquiry"]["intro"].startswith("<p>welcome")
    assert body["event_booking"] == {"make_booking_button_label": "Book"}
    assert body["school_policy_agreement_items"] == [{"id": "p1"}]


def test_page_text_refuses_unknown_keys_lists_and_wrong_shapes(app: App, api: FakeApi) -> None:
    with pytest.raises(ToolError, match="'enquiry.heading'. Available here: intro, page_header"):
        update_page_text(app, {"enquiry": {"heading": "Hello"}}, True)
    with pytest.raises(ToolError, match="'school_policy_agreement_items' is a list"):
        update_page_text(app, {"school_policy_agreement_items": []}, True)
    with pytest.raises(ToolError, match="'enquiry' is a group of settings"):
        update_page_text(app, {"enquiry": "Hello"}, True)
    with pytest.raises(ToolError, match="'school_level_label' takes a single value"):
        update_page_text(app, {"school_level_label": {"text": "Year"}}, True)

    assert api.writes() == []


def test_year_levels_change_one_campus_or_all(app: App, api: FakeApi) -> None:
    levels = [
        YearLevelChange(
            year_level="Form 2", available=True, entry_years=[2028, 2027], campus="Junior Campus"
        ),
        YearLevelChange(year_level=7, label="Seventh"),
    ]

    result = update_year_levels(app, levels, 6, True)

    method, path, body = api.writes()[0]
    rows = {row["entry_grade"]: row for row in body["entry_grade_settings"]}
    senior, junior = rows[8]["campus_entry_years_settings"]
    assert (method, path) == ("PUT", "entry-grade-settings/")
    assert body["first_grade_age"] == 6
    assert rows[7]["label"] == "Seventh"
    assert junior["is_available"] is True
    assert junior["eoi_entry_years"] == [2027, 2028]
    assert junior["evt_entry_years"] == [2027, 2028]
    assert senior["is_available"] is False
    assert senior["eoi_entry_years"] == []
    assert by_field(result) == {
        "first_grade_age": (5, 6),
        "Year 7.label": ("", "Seventh"),
        "Year 8.Junior Campus.available": (False, True),
        "Year 8.Junior Campus.entry_years": ("none", "2027-2028"),
    }


def test_year_levels_names_the_choices_when_one_is_unknown(app: App) -> None:
    with pytest.raises(ToolError, match="No year level 'Year 9'. Year levels: Year 7, Form 2"):
        update_year_levels(app, [YearLevelChange(year_level="Year 9", available=True)], None, False)
    with pytest.raises(ToolError, match="No campus called 'North'"):
        update_year_levels(
            app, [YearLevelChange(year_level="Year 7", available=True, campus="North")], None, False
        )
    with pytest.raises(ToolError, match="Pass at least one year level change"):
        update_year_levels(app, [], None, False)


def test_field_options_and_flags_are_merged(app: App, api: FakeApi) -> None:
    result = update_field(
        app, "parent", "how_hear", None, None, {"enq": True}, ["Website", "Open Day"], True
    )

    method, path, body = api.writes()[0]
    assert result["field"] == "parent.how_hear"
    assert by_field(result) == {
        "mandatory.enq": (False, True),
        "options": (["Website", "Friend"], ["Website", "Open Day"]),
    }
    assert (method, path) == ("PUT", "metafields/")
    assert body["block"] == "parent"
    assert body["field"] == "how_hear"
    assert body["label"] == "how did you hear about us"
    assert body["mandatory"] == {"enq": True, "cust": False}
    assert body["options"] == ["Website", "Open Day"]
    assert "disabled_options" not in body


def test_field_refuses_what_the_field_does_not_have(app: App, api: FakeApi) -> None:
    with pytest.raises(ToolError, match="No field block 'student'. Blocks: parent"):
        update_field(app, "student", "title", "Title", None, None, None, True)
    with pytest.raises(ToolError, match="No field 'nickname' in parent. Fields: first_name"):
        update_field(app, "parent", "nickname", "Nickname", None, None, None, True)
    with pytest.raises(ToolError, match="parent.title has no enabled setting for enr"):
        update_field(app, "parent", "title", None, {"enr": True}, None, None, True)
    with pytest.raises(ToolError, match="parent.title is not a choice field"):
        update_field(app, "parent", "title", None, None, None, ["Dr"], True)
    with pytest.raises(ToolError, match="Pass at least one of label"):
        update_field(app, "parent", "title", None, None, None, None, True)

    assert api.writes() == []


def test_event_settings_add_only_new_kinds(app: App, api: FakeApi) -> None:
    result = update_event_settings(
        app, ["open day", "School Tour", "school tour"], {"event_reminder_hours": 48}, True
    )

    kinds_body, settings_body = [body for _, _, body in api.writes()]
    assert by_field(result) == {
        "event_kinds": (["Open Day"], ["Open Day", "School Tour"]),
        "event_reminder_hours": (24, 48),
    }
    assert [kind["label"] for kind in kinds_body["event_kind_options"]] == [
        "School Tour",
        "Open Day",
    ]
    assert kinds_body["event_kind_options"][0]["slug"] == "school-tour"
    assert kinds_body["event_kind_options"][1]["id"] == "k1"
    assert settings_body["event_reminder_hours"] == 48


def test_event_settings_refuse_the_kind_list_as_a_setting(app: App) -> None:
    with pytest.raises(ToolError, match="'event_kind_options' is not a single-value event setting"):
        update_event_settings(app, None, {"event_kind_options": "x"}, False)
    with pytest.raises(ToolError, match="Pass event kinds to add or turn off"):
        update_event_settings(app, None, None, False)


def test_a_custom_field_can_become_a_choice_field(app: App, api: FakeApi) -> None:
    api.store["metafields/"]["field_settings"]["parent"]["custom_field_1"] = {
        "label": "Custom Field",
        "input_type": "INPUT",
        "options": [],
        "enabled": {"enq": False},
        "mandatory": {"enq": False},
    }

    result = update_field(
        app,
        "parent",
        "custom_field_1",
        "I am a",
        {"enq": True},
        None,
        ["Student", "Carer"],
        True,
        "SELECT",
    )

    _, _, body = api.writes()[0]
    assert by_field(result)["input_type"] == ("INPUT", "SELECT")
    assert body["input_type"] == "SELECT"
    assert body["options"] == ["Student", "Carer"]
    with pytest.raises(ToolError, match="parent.title is a built-in field, so its type is fixed"):
        update_field(app, "parent", "title", None, None, None, None, True, "SELECT")
    with pytest.raises(ToolError, match="No input type 'DROPDOWN'. Types: CHECKBOX, INPUT"):
        update_field(app, "parent", "custom_field_1", None, None, None, None, True, "DROPDOWN")


def test_event_kinds_can_be_switched_off(app: App, api: FakeApi) -> None:
    result = update_event_settings(app, ["Campus Tour"], None, True, ["open day"])

    assert by_field(result)["event_kind 'Open Day' enabled"] == (True, False)
    kinds = {
        kind["label"]: kind["is_enabled"]
        for kind in api.store["event-settings/"]["event_kind_options"]
    }
    assert kinds == {"Campus Tour": True, "Open Day": False}
    with pytest.raises(
        ToolError, match="No event kind called 'Gala'. Choices: Campus Tour, Open Day"
    ):
        update_event_settings(app, None, None, True, ["Gala"])
