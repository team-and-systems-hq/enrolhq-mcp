import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support import FakeApi, by_field

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.automations import SENDS_EMAIL, EventInput, save_automation


def save(app: App, name: str, apply: bool = True, **options: object) -> dict:
    arguments = {
        "when": None,
        "cancel_when": None,
        "delay_hours": None,
        "email_templates": None,
        "set_status": None,
        "only_statuses": None,
        "exclude_statuses": None,
        "only_year_levels": None,
        "only_entry_years": None,
        "only_campuses": None,
        "group": None,
        "active": None,
        "new_name": None,
    }
    return save_automation(app, name, apply=apply, **{**arguments, **options})


def events(*items: dict) -> list[EventInput]:
    return [EventInput(**item) for item in items]


def test_a_new_automation_starts_switched_off(app: App, api: FakeApi) -> None:
    options = {
        "when": events(
            {"event": "enquiry form submitted"},
            {"event": "EVENT_BOOKING_REMINDER", "event_kind": "open day"},
            {"event": "Custom Form Submitted", "form": "Media Consent"},
            {"event": "Lead Submitted", "detail_id": "lead-7"},
        ),
        "cancel_when": events({"event": "EOI_SUBMITTED"}),
        "delay_hours": 72,
        "email_templates": ["Enquiry Parent"],
        "set_status": "Wait List",
        "only_year_levels": ["Year 7", 8],
        "only_campuses": ["Junior Campus"],
    }

    preview = save(app, "Enquiry follow-up", apply=False, **options)

    assert api.writes() == []
    assert (preview["action"], preview["active"]) == ("create", False)
    assert "warning" not in preview
    assert by_field(preview)["when"] == (
        None,
        [
            {"event": "Enquiry Form Submitted"},
            {"event": "Event Booking Reminder (for Carer)", "event_kind": "Open Day"},
            {"event": "Custom Form Submitted", "form": "Media Consent"},
            {"event": "Lead Submitted", "detail_id": "lead-7"},
        ],
    )
    assert by_field(preview)["set_status"] == (None, "Waiting Pool")

    save(app, "Enquiry follow-up", **options)

    assert api.writes() == [
        (
            "POST",
            "followups/",
            {
                "group": None,
                "email_templates": ["t1", "t2"],
                "carer_sms_templates": [],
                "target_application_status": 9,
                "identity_lock_action": "",
                "custom_categories_options": [],
                "exclude_application_statuses": [],
                "allowed_application_statuses": [],
                "allowed_entry_grades": [7, 8],
                "allowed_entry_years": [],
                "allowed_custom_categories_options": [],
                "allowed_attendance_types": [],
                "allowed_campuses": ["c2"],
                "name": "Enquiry follow-up",
                "trigger": {
                    "cancel_event_codes": ["EOI_SUBMITTED"],
                    "delay_hours": 72,
                    "is_active": False,
                    "trigger_event_codes": [
                        "ENQUIRY_FORM_SUBMITTED",
                        "EVENT_BOOKING_REMINDER:k1",
                        "CUSTOM_FORM_COMPLETED:f-custom",
                        "LEAD_SUBMITTED:lead-7",
                    ],
                },
            },
        )
    ]


def test_a_change_keeps_everything_that_was_not_named(app: App, api: FakeApi) -> None:
    result = save(
        app,
        "tour reminder",
        delay_hours=24,
        only_statuses=[],
        group="Tours",
        new_name="Tour reminder (1 day)",
    )

    assert result["warning"] == SENDS_EMAIL
    assert (result["automation"], result["new_group"]) == ("Tour reminder (1 day)", "Tours")
    assert by_field(result) == {
        "name": ("Tour reminder", "Tour reminder (1 day)"),
        "delay_hours": (48, 24),
        "only_statuses": (["Waiting Pool"], []),
        "group": ("Reminders", "Tours"),
    }
    groups, saved = api.writes()
    assert groups == (
        "PUT",
        "followup-groups/batch_update/",
        [{"id": "ag1", "name": "Reminders"}, {"name": "Tours"}],
    )
    method, path, body = saved
    assert (method, path) == ("PUT", "followups/a1/")
    assert body["group"] == "new-2"
    assert body["carer_sms_templates"] == ["sms1"]
    assert body["allowed_entry_grades"] == [7]
    assert body["allowed_application_statuses"] == []
    assert body["trigger"] == {
        "id": "tr1",
        "delay_hours": 24,
        "trigger_event_codes": ["EVENT_BOOKING_REMINDER:k1", "EVENT_BOOKING_REMINDER:gone"],
        "cancel_event_codes": [],
        "is_active": True,
    }


def test_switching_off_and_clearing_an_action(app: App, api: FakeApi) -> None:
    result = save(app, "Tour reminder", active=False, email_templates=[], group="")

    assert "warning" not in result
    assert by_field(result) == {
        "active": (True, False),
        "email_templates": (["Tour reminder"], []),
        "group": ("Reminders", None),
    }
    body = api.writes()[0][2]
    assert (body["group"], body["email_templates"]) == (None, [])
    assert body["trigger"]["is_active"] is False


@pytest.mark.parametrize(
    ("name", "options", "message"),
    [
        ("Welcome", {"delay_hours": 2}, "No automation called 'Welcome'. To create it"),
        ("Tour reminder", {}, "Pass at least one thing to change"),
        ("Tour reminder", {"when": []}, "needs at least one event"),
        (
            "Tour reminder",
            {"when": events({"event": "Offer Sent"})},
            "No event called 'Offer Sent'",
        ),
        (
            "Tour reminder",
            {"when": events({"event": "EVENT_BOOKING_REMINDER"})},
            "'Event Booking Reminder \\(for Carer\\)' needs event_kind",
        ),
        (
            "Tour reminder",
            {"when": events({"event": "Enquiry Form Submitted", "form": "Media Consent"})},
            "'Enquiry Form Submitted' does not take form",
        ),
        (
            "Tour reminder",
            {"when": events({"event": "EVENT_REMINDER", "event_kind": "Fete"})},
            "No event kind called 'Fete'. Choices: Open Day",
        ),
        ("Tour reminder", {"email_templates": ["Welcome"]}, "No email template called 'Welcome'"),
        ("Tour reminder", {"set_status": "Offered"}, "No application status called 'Offered'"),
        ("Tour reminder", {"only_year_levels": ["Year 9"]}, "No year level 'Year 9'"),
        ("Tour reminder", {"only_campuses": ["North"]}, "No campus called 'North'"),
        (
            "New one",
            {"when": events({"event": "EOI_SUBMITTED"}), "active": True},
            "An automation that is on needs something to do",
        ),
    ],
)
def test_an_automation_is_refused_with_the_reason(
    app: App, api: FakeApi, name: str, options: dict, message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        save(app, name, **options)
    assert api.writes() == []


def test_two_automations_with_one_name_are_never_changed(app: App, api: FakeApi) -> None:
    api.store["followups/"].append({**api.store["followups/"][0], "id": "a2"})

    with pytest.raises(ToolError, match="2 automations are called 'Tour reminder'. Rename"):
        save(app, "Tour reminder", active=False)
    assert api.writes() == []


def test_an_automation_is_not_renamed_onto_another(app: App, api: FakeApi) -> None:
    api.store["followups/"].append({**api.store["followups/"][0], "id": "a2", "name": "Welcome"})

    with pytest.raises(ToolError, match="An automation called 'Welcome' already exists"):
        save(app, "Tour reminder", new_name=" welcome ")
    save(app, "Tour reminder", new_name="TOUR REMINDER")

    assert [body["name"] for _, _, body in api.writes()] == ["TOUR REMINDER"]


def test_the_schools_own_label_wins_over_another_status_default(app: App, api: FakeApi) -> None:
    rows = api.store["application-status-settings/"]
    rows[0]["status_label"] = "Wait List"

    save(app, "Tour reminder", set_status="wait list", only_statuses=["Enquiry - Online"])

    body = api.writes()[0][2]
    assert body["target_application_status"] == 0
    assert body["allowed_application_statuses"] == [0]
