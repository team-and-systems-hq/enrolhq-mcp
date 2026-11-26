import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support import HOST, FakeApi

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.read import get_setup, school_context


def read(app: App, area: str, **options: object) -> dict:
    arguments = {
        "campus": None,
        "section": None,
        "block": None,
        "form": None,
        "full": False,
        "event": None,
        "name": None,
    }
    return get_setup(app, area, **{**arguments, **options})["settings"]


def test_school_context_uses_the_schools_own_words(app: App, locked_app: App) -> None:
    context = school_context(app)

    assert context["school"] == {
        "name": "Example Grammar",
        "address": HOST,
        "timezone": "Australia/Sydney",
        "country_code": "AU",
    }
    assert context["saving_enabled"] is True
    assert school_context(locked_app)["saving_enabled"] is False
    assert context["campuses"] == [
        {"name": "Senior Campus", "is_default": True},
        {"name": "Junior Campus", "is_default": False},
    ]
    assert context["year_levels_offered"] == ["Year 7"]
    assert context["application_statuses"] == ["Enquiry - Online", "Waiting Pool"]
    assert context["event_kinds"] == ["Open Day"]


def test_reading_makes_no_writes(app: App, api: FakeApi) -> None:
    for area in ("school_details", "campus", "branding", "page_text", "year_levels"):
        read(app, area)
    for area in ("fields", "event_settings", "events", "forms", "email_templates"):
        read(app, area)
    for area in ("email_signatures", "email_merge_tags", "automations", "automation_events"):
        read(app, area)

    assert api.writes() == []


def test_school_details_separates_single_values_from_lists(app: App) -> None:
    assert read(app, "school_details") == {
        "name": "Example Grammar",
        "timezone": "Australia/Sydney",
        "country_code": "AU",
        "other": {"business_number_abbreviation": "ABN"},
        "lists_managed_in_enrolhq": {"attendance_types": 1},
    }


def test_campus_lists_which_images_are_set(app: App) -> None:
    main = read(app, "campus")
    junior = read(app, "campus", campus="junior campus")

    assert main["name"] == "Senior Campus"
    assert main["images_set"] == ["logo_dark"]
    assert "cms_images" not in main
    assert junior["name"] == "Junior Campus"


def test_branding_names_fonts(app: App) -> None:
    assert read(app, "branding") == {
        "primary_color": "#112233",
        "secondary_color": "#445566",
        "header_themes": {
            "lead": "dark",
            "enq": "dark",
            "evt": "dark",
            "eoi": "dark",
            "enr": "dark",
            "cust": "dark",
        },
        "fonts": {
            "light": None,
            "regular": "DINOT Regular",
            "medium": None,
            "bold": None,
            "brand": None,
        },
        "font_library": ["DINOT Regular", "Playfair Display"],
    }


def test_page_text_is_an_outline_until_a_section_is_named(app: App) -> None:
    overview = read(app, "page_text")
    section = read(app, "page_text", section="enquiry")

    assert overview["school_level_label"] == "Year"
    assert overview["enquiry"] == {"keys": ["intro", "page_header"]}
    assert overview["school_policy_agreement_items"] == {"items": 1}
    assert section["enquiry"]["page_header"] == "Enquire"
    assert len(section["enquiry"]["intro"]) > 300
    with pytest.raises(ToolError, match="No page_text section 'enqiry'. Sections: enquiry"):
        read(app, "page_text", section="enqiry")


def test_year_levels_are_compact(app: App, api: FakeApi) -> None:
    junior = api.store["entry-grade-settings/"]["entry_grade_settings"][0][
        "campus_entry_years_settings"
    ][1]
    junior.update(is_available=True, eoi_entry_years=[2027, 2028, 2030], enq_entry_years=[2027])

    levels = read(app, "year_levels")["year_levels"]

    assert levels[0] == {
        "year_level": "Year 7",
        "entry_grade": 7,
        "offered_at": {
            "Senior Campus": "2027",
            "Junior Campus": {
                "eoi": "2027-2028, 2030",
                "enr": "none",
                "enq": "2027",
                "evt": "none",
            },
        },
        "not_offered_at": [],
    }
    assert levels[1] == {
        "year_level": "Form 2",
        "entry_grade": 8,
        "offered_at": {},
        "not_offered_at": ["Senior Campus", "Junior Campus"],
    }


def test_events_are_summarised_until_one_is_named(app: App, api: FakeApi) -> None:
    api.store["staff-events/"].append(
        {
            "id": "e1",
            "name": "Principal's Tour",
            "kind": "k1",
            "campus": "c2",
            "is_unlisted": False,
            "description": "<p>Tour</p>",
            "location": "<p>Reception</p>",
            "attendees_limit_per_booking": 4,
            "sessions": [
                {
                    "id": "s2",
                    "name": "Later",
                    "date": "2027-02-09",
                    "start_time": {"HH": "09", "mm": "30"},
                    "end_time": None,
                    "capacity": 20,
                    "registrations_limit": 6,
                },
                {
                    "id": "s1",
                    "name": "Earlier",
                    "date": "2027-02-02",
                    "start_time": {"HH": "09", "mm": "30"},
                    "end_time": {"HH": "10", "mm": "30"},
                    "capacity": 20,
                    "registrations_limit": None,
                },
            ],
        }
    )

    summary = read(app, "events")
    detail = read(app, "events", event="principal's tour")["event"]

    assert summary == {
        "event_count": 1,
        "events": [
            {
                "name": "Principal's Tour",
                "kind": "Open Day",
                "campus": "Junior Campus",
                "is_unlisted": False,
                "session_count": 2,
                "first_session": "2027-02-02",
                "last_session": "2027-02-09",
            }
        ],
    }
    assert detail["attendees_limit_per_booking"] == 4
    assert detail["sessions"] == [
        {
            "name": "Earlier",
            "date": "2027-02-02",
            "start_time": "09:30",
            "end_time": "10:30",
            "capacity": 20,
            "registrations_limit": None,
        },
        {
            "name": "Later",
            "date": "2027-02-09",
            "start_time": "09:30",
            "end_time": None,
            "capacity": 20,
            "registrations_limit": 6,
        },
    ]
    with pytest.raises(ToolError, match="No event called 'Open Morning'. Events: Principal's Tour"):
        read(app, "events", event="Open Morning")


def test_a_long_events_list_shows_the_latest(app: App, api: FakeApi) -> None:
    api.store["staff-events/"].extend(
        {
            "id": f"e{number}",
            "name": f"Tour {number}",
            "kind": "k1",
            "campus": "c1",
            "sessions": [{"id": f"s{number}", "date": f"2027-01-{number:02d}"}],
        }
        for number in range(1, 32)
    )

    summary = read(app, "events")

    assert summary["event_count"] == 31
    assert len(summary["events"]) == 30
    assert summary["events"][0]["name"] == "Tour 31"
    assert summary["note"].startswith("Showing the 30 events with the latest sessions")


def test_fields_lists_blocks_then_one_block(app: App) -> None:
    blocks = read(app, "fields")
    parent = read(app, "fields", block="parent")

    assert blocks == {"blocks": {"parent": ["first_name", "how_hear", "title"]}}
    assert parent["permanent_fields"] == ["first_name"]
    assert parent["fields"]["how_hear"]["options"] == ["Website", "Friend"]
    with pytest.raises(ToolError, match="No field block 'carer'. Blocks: parent"):
        read(app, "fields", block="carer")


def test_form_is_summarised_unless_full(app: App) -> None:
    summary = read(app, "form", form="media consent")
    full = read(app, "form", form="media-consent", full=True)

    assert summary["title"] == "Media Consent"
    assert summary["latest_version_is_published"] is True
    assert summary["settings"] == {
        "title": "Media Consent",
        "slug": "media-consent",
        "active": False,
        "private": False,
        "only_statuses": ["Waiting Pool"],
        "only_year_levels": [],
        "only_entry_years": [2027],
        "only_campuses": [],
        "introduction_html": "",
        "confirmation_html": "<p>Thanks.</p>",
    }
    assert summary["steps"] == [
        {
            "title": "Consent",
            "name": "consent",
            "elements": [
                {"element_type": "RADIO", "name": "photo_ok", "label": "Photos may be published"}
            ],
        }
    ]
    assert full["steps"][0]["elements"][0]["options"] == ["Yes", "No"]


def test_a_built_in_form_cannot_be_opened_for_editing(app: App) -> None:
    with pytest.raises(ToolError, match="'Enquiry' is a built-in form"):
        read(app, "form", form="Enquiry")


def test_email_templates_are_listed_once_per_name(app: App) -> None:
    listed = read(app, "email_templates")

    assert listed["template_count"] == 4
    assert listed["templates"][0] == {
        "name": "Enquiry Parent",
        "recipients": ["Primary Carer", "Secondary Carers"],
        "group": "Enquiry",
        "kind": "ENQUIRY_PARENT",
        "subject": "{{ school.settings.name }} enquiry",
    }
    assert [row["name"] for row in listed["templates"]] == [
        "Enquiry Parent",
        "Enquiry Staff",
        "Tour reminder",
    ]


def test_an_email_template_is_read_in_full_for_every_recipient(app: App) -> None:
    versions = read(app, "email_template", name="enquiry parent")["templates"]

    assert [version["recipient"] for version in versions] == ["Primary Carer", "Secondary Carers"]
    assert versions[0] == {
        "name": "Enquiry Parent",
        "group": "Enquiry",
        "subject": "{{ school.settings.name }} enquiry",
        "body_html": "<div>Dear {{ profile.parents_salutation }},</div>",
        "from_email": "",
        "signature": "Registrar",
        "staff_recipients": [],
        "recipient": "Primary Carer",
        "kind": "ENQUIRY_PARENT",
        "system": False,
        "is_archived": False,
        "attachments": ["prospectus.pdf"],
    }
    assert read(app, "email_template", name="Enquiry Staff")["templates"][0]["system"] is True
    assert read(app, "email_signatures") == {
        "signatures": [{"name": "Registrar", "body_html": "<div>Sam Lee</div>"}]
    }
    with pytest.raises(ToolError, match="No email template called 'Welcome'"):
        read(app, "email_template", name="Welcome")
    with pytest.raises(ToolError, match="Name the email template"):
        read(app, "email_template")


def test_merge_tags_are_counted_until_a_kind_is_named(app: App) -> None:
    assert read(app, "email_merge_tags")["kinds"] == {"PROFILE": 1, "SCHOOL": 1}
    assert read(app, "email_merge_tags", section="school") == {
        "kind": "SCHOOL",
        "tags": [
            {
                "label": "School name",
                "tag": "{{ school.settings.name }}",
                "description": "As set in school details",
            }
        ],
    }
    with pytest.raises(ToolError, match="No merge tag kind 'student'. Kinds: PROFILE, SCHOOL"):
        read(app, "email_merge_tags", section="student")


def test_automations_are_read_in_the_schools_own_words(app: App) -> None:
    listed = read(app, "automations")
    one = read(app, "automation", name="tour reminder")

    assert listed["automation_count"] == 1
    assert listed["automations"][0]["email_templates"] == ["Tour reminder"]
    assert "cancel_when" not in listed["automations"][0]
    assert one == {
        "name": "Tour reminder",
        "active": True,
        "group": "Reminders",
        "when": [
            {"event": "Event Booking Reminder (for Carer)", "event_kind": "Open Day"},
            {
                "event": "Event Booking Reminder (for Carer)",
                "event_kind": None,
                "missing_id": "gone",
            },
        ],
        "cancel_when": [],
        "delay_hours": 48,
        "email_templates": ["Tour reminder"],
        "set_status": None,
        "only_statuses": ["Waiting Pool"],
        "exclude_statuses": [],
        "only_year_levels": ["Year 7"],
        "only_entry_years": [2027],
        "only_campuses": ["Senior Campus"],
        "managed_in_enrolhq": {"sms_templates": 1},
    }
    with pytest.raises(ToolError, match="No automation called 'Welcome'"):
        read(app, "automation", name="Welcome")


def test_two_automations_with_one_name_are_not_guessed_between(app: App, api: FakeApi) -> None:
    api.store["followups/"].append({**api.store["followups/"][0], "id": "a2"})

    with pytest.raises(ToolError, match="2 automations are called 'Tour reminder'. Rename"):
        read(app, "automation", name="Tour reminder")


def test_form_wording_is_shown_per_campus_when_it_differs(app: App, api: FakeApi) -> None:
    pages = api.store["forms/staff/f-custom/"]["campus_cms_settings"]
    pages.append(
        {
            "id": "page2",
            "campus": "c2",
            "introductory_html": "<p>Juniors</p>",
            "after_submit_settings": {"action": "REDIRECT_TO_PARENT_DASHBOARD"},
        }
    )

    settings = read(app, "form", form="Media Consent")["settings"]

    assert settings["introduction_html"] == {"Senior Campus": "", "Junior Campus": "<p>Juniors</p>"}
    assert settings["confirmation_html"] == {"Senior Campus": "<p>Thanks.</p>", "Junior Campus": ""}


def test_automation_events_say_what_each_one_needs(app: App) -> None:
    listed = read(app, "automation_events")

    assert listed["event_kinds"] == ["Open Day"]
    assert listed["events"] == [
        {"event": "Enquiry Form Submitted", "code": "ENQUIRY_FORM_SUBMITTED"},
        {"event": "Expression of Interest Submitted/Paid", "code": "EOI_SUBMITTED"},
        {
            "event": "Event Booking Reminder (for Carer)",
            "code": "EVENT_BOOKING_REMINDER",
            "needs": "event_kind",
            "fires_hours_before": 168,
        },
        {
            "event": "Event Reminder (for Staff)",
            "code": "EVENT_REMINDER",
            "needs": "event_kind",
            "about_staff": True,
            "fires_hours_before": 168,
        },
        {"event": "Custom Form Submitted", "code": "CUSTOM_FORM_COMPLETED", "needs": "form"},
        {"event": "Lead Submitted", "code": "LEAD_SUBMITTED", "needs": "detail_id"},
    ]
