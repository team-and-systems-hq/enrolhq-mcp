import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support import HOST, FakeApi, by_field

from enrolhq_mcp.api import App
from enrolhq_mcp.texts import FORM_GUIDE
from enrolhq_mcp.tools.forms import (
    create_form,
    prepare_steps,
    publish_form,
    save_form_draft,
    update_form_settings,
)


def steps() -> list[dict]:
    return [
        {
            "title": "Consent",
            "name": "consent",
            "elements": [
                {
                    "element_type": "RADIO",
                    "name": "photo_ok",
                    "label": "Photos may be published",
                    "is_required": True,
                    "options": ["Yes", "No", "Ask me each time"],
                },
                {"element_type": "INPUT", "name": "known_as", "label": "Name to use in captions"},
            ],
        },
        {
            "title": "Sign",
            "name": "sign",
            "elements": [
                {"element_type": "HTML", "name": "declaration", "content": "<div>I agree.</div>"},
                {"element_type": "SIGNATURE", "name": "signature"},
            ],
        },
    ]


def test_missing_common_keys_are_filled_in() -> None:
    prepared = prepare_steps(steps())

    assert prepared[0]["elements"][1] == {
        "element_type": "INPUT",
        "name": "known_as",
        "label": "Name to use in captions",
        "description": "",
        "is_required": False,
        "is_enabled": True,
        "css_class": "",
        "css_style": "",
    }
    assert prepared[0]["elements"][0]["is_required"] is True
    assert prepared[1]["elements"][1]["signature_settings"] == {
        "is_enabled": True,
        "is_identification_documents_required": False,
        "is_principal_signature_visible": False,
        "sole_parent_html": "",
    }


@pytest.mark.parametrize(
    ("broken", "message"),
    [
        ([], "at least one step"),
        ([{"title": "A", "name": "a"}], "Step 1: every step needs title, name and elements"),
        ([{"title": "A", "name": "Step One", "elements": [{}]}], "the name 'Step One' must be"),
        ([{"title": "A", "name": "a", "elements": []}], "a step needs at least one element"),
        ([{"title": "A", "name": "a", "elements": [{"name": "x"}]}], "needs element_type and name"),
        (
            [{"title": "A", "name": "a", "elements": [{"element_type": "INPUT", "name": "x"}]}],
            "element 'x': a INPUT element needs a label",
        ),
        (
            [
                {
                    "title": "A",
                    "name": "a",
                    "elements": [
                        {"element_type": "SELECT", "name": "x", "label": "X", "options": []}
                    ],
                }
            ],
            "a SELECT element needs a non-empty list of text options",
        ),
        (
            [{"title": "A", "name": "a", "elements": [{"element_type": "HTML", "name": "x"}]}],
            "a HTML element needs content",
        ),
        (
            [
                {
                    "title": "A",
                    "name": "a",
                    "elements": [{"element_type": "SIGNATURE", "name": "x"}],
                },
                {
                    "title": "B",
                    "name": "b",
                    "elements": [{"element_type": "SIGNATURE", "name": "x"}],
                },
            ],
            "Step 2: the element name 'x' is already used",
        ),
        (
            [
                {
                    "title": "A",
                    "name": "a",
                    "elements": [{"element_type": "SIGNATURE", "name": "x"}],
                },
                {
                    "title": "B",
                    "name": "a",
                    "elements": [{"element_type": "SIGNATURE", "name": "y"}],
                },
            ],
            "Step 2: the step name 'a' is used twice",
        ),
    ],
)
def test_a_broken_form_is_refused_with_the_reason(broken: list[dict], message: str) -> None:
    with pytest.raises(ToolError, match=message):
        prepare_steps(broken)


def test_a_draft_preview_lists_what_would_change(app: App, api: FakeApi) -> None:
    result = save_form_draft(app, "Media Consent", steps(), None, False)

    assert result["applied"] is False
    assert result["form"] == "Media Consent"
    assert result["preview_page"] == f"https://{HOST}/preview/form/media-consent/"
    assert result["replaces_an_unpublished_draft"] is False
    assert by_field(result) == {
        "steps": (["Consent"], ["Consent", "Sign"]),
        "elements_added": ([], ["known_as", "declaration", "signature"]),
        "elements_changed": ([], ["photo_ok"]),
    }
    assert api.writes() == []


def test_a_draft_is_saved_unpublished(app: App, api: FakeApi) -> None:
    overrides = {"parent": {"title": {"enabled": False, "mandatory": False}}}

    result = save_form_draft(app, "media-consent", steps(), overrides, True)
    again = save_form_draft(app, "media-consent", steps(), None, False)

    method, path, body = api.writes()[0]
    assert result["applied"] is True
    assert (method, path) == ("PUT", "forms/staff/f-custom/")
    assert body["title"] == "Media Consent"
    assert body["schema"]["is_published"] is False
    assert body["schema"]["local_fields_settings"] == overrides
    assert [step["name"] for step in body["schema"]["schema_data"]] == ["consent", "sign"]
    assert body["schema"]["schema_data"][0]["elements"][1]["css_class"] == ""
    assert again["changes"] == []
    assert again["replaces_an_unpublished_draft"] is True


def test_field_overrides_are_checked_against_the_schools_fields(app: App, api: FakeApi) -> None:
    overrides = {
        "parent": {
            "nickname": {"enabled": True, "mandatory": False},
            "first_name": {"enabled": False, "mandatory": False},
        }
    }

    with pytest.raises(ToolError) as error:
        save_form_draft(app, "Media Consent", steps(), overrides, True)

    assert "parent.nickname: no such field" in str(error.value)
    assert "parent.first_name: permanent field" in str(error.value)
    assert api.writes() == []


def test_publishing_a_draft_changes_what_parents_see(app: App, api: FakeApi) -> None:
    save_form_draft(app, "Media Consent", steps(), None, True)

    preview = publish_form(app, "Media Consent", True, False)
    result = publish_form(app, "Media Consent", True, True)
    again = publish_form(app, "Media Consent", True, True)

    method, path, body = api.writes()[-1]
    assert preview["applied"] is False
    assert by_field(result) == {"published": (False, True), "is_active": (False, True)}
    assert result["steps"] == ["Consent", "Sign"]
    assert result["element_count"] == 4
    assert (method, path) == ("PUT", "forms/staff/f-custom/")
    assert body["schema"]["is_published"] is True
    assert body["is_active"] is True
    assert len(api.writes()) == 2
    assert again["changes"] == []


def test_built_in_and_unknown_forms_are_refused(app: App) -> None:
    with pytest.raises(ToolError, match="'Enquiry' is a built-in form"):
        save_form_draft(app, "Enquiry", steps(), None, False)
    with pytest.raises(
        ToolError, match="No form called 'Excursion'. Forms: Enquiry, Media Consent"
    ):
        publish_form(app, "Excursion", False, False)


def test_the_guide_covers_every_element_type_the_tool_checks() -> None:
    for element_type in ("INPUT", "TEXTAREA", "SELECT", "RADIO", "CHECKBOX", "HTML", "SIGNATURE"):
        assert element_type in FORM_GUIDE


def settings(app: App, form: str, apply: bool = True, **options: object) -> dict:
    arguments = {
        "title": None,
        "slug": None,
        "active": None,
        "private": None,
        "only_statuses": None,
        "only_year_levels": None,
        "only_entry_years": None,
        "only_campuses": None,
        "introduction_html": None,
        "confirmation_html": None,
    }
    return update_form_settings(app, form, apply=apply, **{**arguments, **options})


def test_a_new_form_starts_as_an_inactive_draft(app: App, api: FakeApi) -> None:
    preview = create_form(app, "Excursion Consent", steps(), None, None, False)

    assert api.writes() == []
    assert preview["preview_page"] == f"https://{HOST}/preview/form/excursion-consent/"
    assert by_field(preview) == {
        "form": (None, "Excursion Consent"),
        "slug": (None, "excursion-consent"),
        "steps": ([], ["Consent", "Sign"]),
        "elements_added": ([], ["photo_ok", "known_as", "declaration", "signature"]),
    }

    create_form(app, "Excursion Consent", steps(), "excursions", None, True)

    method, path, body = api.writes()[0]
    assert (method, path) == ("POST", "forms/staff/")
    assert (body["title"], body["form_slug"]) == ("Excursion Consent", "excursions")
    assert (body["is_active"], body["schema"]["is_published"]) == (False, False)
    assert [step["name"] for step in body["schema"]["schema_data"]] == ["consent", "sign"]
    assert [page["campus"] for page in body["campus_cms_settings"]] == ["c1"]
    with pytest.raises(ToolError, match="A form called 'Media Consent' already exists"):
        create_form(app, "media consent", steps(), None, None, True)
    with pytest.raises(ToolError, match="'Enquiry' is the name of a built-in form"):
        create_form(app, "enquiry", steps(), None, None, True)
    with pytest.raises(ToolError, match="The address 'media-consent' is already used by"):
        create_form(app, "Camp 2027", steps(), "media-consent", None, True)
    with pytest.raises(ToolError, match="Give the form a title, and a slug"):
        create_form(app, "Camp", steps(), "Camp Form!", None, True)
    assert len(api.writes()) == 1


def test_form_settings_change_and_the_steps_stay(app: App, api: FakeApi) -> None:
    options = {
        "title": "Photo Consent",
        "only_statuses": [],
        "only_year_levels": ["Year 7"],
        "only_campuses": ["Junior Campus"],
        "introduction_html": "<p>Please read.</p>",
        "confirmation_html": "<p>All done.</p>",
    }

    preview = settings(app, "Media Consent", apply=False, **options)

    assert api.writes() == []
    assert by_field(preview) == {
        "title": ("Media Consent", "Photo Consent"),
        "only_statuses": (["Waiting Pool"], []),
        "only_year_levels": ([], ["Year 7"]),
        "only_campuses": ([], ["Junior Campus"]),
        "introduction_html": ("", "<p>Please read.</p>"),
        "confirmation_html": ("<p>Thanks.</p>", "<p>All done.</p>"),
    }

    settings(app, "Media Consent", **options)

    method, path, body = api.writes()[0]
    assert (method, path) == ("PUT", "forms/staff/f-custom/")
    assert (body["title"], body["allowed_entry_grades"], body["allowed_campuses"]) == (
        "Photo Consent",
        [7],
        ["c2"],
    )
    assert body["allowed_entry_years"] == [2027]
    assert body["campus_cms_settings"] == [
        {
            "id": "page1",
            "campus": "c1",
            "introductory_html": "<p>Please read.</p>",
            "after_submit_settings": {
                "action": "SHOW_CONFIRMATION",
                "confirmation_html": "<p>All done.</p>",
            },
        }
    ]
    assert body["schema"]["schema_data"][0]["name"] == "consent"
    with pytest.raises(ToolError, match="Pass at least one setting to change"):
        settings(app, "media-consent")


def test_a_form_that_redirects_has_no_confirmation_wording(app: App, api: FakeApi) -> None:
    page = api.store["forms/staff/f-custom/"]["campus_cms_settings"][0]
    page["after_submit_settings"]["action"] = "REDIRECT_TO_PARENT_DASHBOARD"

    with pytest.raises(ToolError, match="shows no confirmation text"):
        settings(app, "Media Consent", confirmation_html="<p>Thanks.</p>")
    assert api.writes() == []


def test_form_wording_changes_on_every_campus_page_and_says_so(app: App, api: FakeApi) -> None:
    pages = api.store["forms/staff/f-custom/"]["campus_cms_settings"]
    pages.append(
        {
            "id": "page2",
            "campus": "c2",
            "introductory_html": "<p>Juniors</p>",
            "after_submit_settings": {"action": "SHOW_CONFIRMATION", "confirmation_html": "Bye"},
        }
    )

    result = settings(app, "Media Consent", introduction_html="<p>Welcome</p>")

    assert by_field(result) == {
        "introduction_html": (
            {"Senior Campus": "", "Junior Campus": "<p>Juniors</p>"},
            "<p>Welcome</p>",
        )
    }
    body = api.writes()[0][2]
    assert [page["introductory_html"] for page in body["campus_cms_settings"]] == [
        "<p>Welcome</p>",
        "<p>Welcome</p>",
    ]
    assert [page["id"] for page in body["campus_cms_settings"]] == ["page1", "page2"]


def test_a_private_form_has_no_audience(app: App, api: FakeApi) -> None:
    with pytest.raises(ToolError, match="A private form is reached only through a link"):
        settings(app, "Media Consent", private=True, only_year_levels=["Year 7"])
    assert api.writes() == []

    result = settings(app, "Media Consent", private=True)

    assert by_field(result) == {
        "private": (False, True),
        "only_statuses": (["Waiting Pool"], []),
        "only_entry_years": ([2027], []),
    }
    body = api.writes()[0][2]
    assert (body["is_private"], body["allowed_entry_years"]) == (True, [])
    assert body["allowed_application_statuses"] == []


def test_a_form_that_creates_students_is_not_limited_by_status(app: App, api: FakeApi) -> None:
    api.store["forms/staff/f-custom/"]["is_profile_creation_allowed"] = True

    with pytest.raises(ToolError, match="creates new student records"):
        settings(app, "Media Consent", only_statuses=["Waiting Pool"])
    assert api.writes() == []
