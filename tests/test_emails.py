import json

import pytest
from enrolhq import ValidationError
from mcp.server.mcpserver.exceptions import ToolError
from support import FakeApi, by_field

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.emails import save_email_signature, save_email_template


def save(app: App, name: str, apply: bool = True, **options: object) -> dict:
    arguments = {
        "subject": None,
        "body_html": None,
        "recipient": None,
        "group": None,
        "from_email": None,
        "signature": None,
        "staff_recipients": None,
        "marketing": False,
        "new_name": None,
    }
    return save_email_template(app, name, apply=apply, **{**arguments, **options})


def test_a_change_reaches_every_recipient_version(app: App, api: FakeApi) -> None:
    preview = save(app, "enquiry parent", apply=False, subject="Thanks for enquiring")

    assert preview["applied"] is False
    assert api.writes() == []
    assert preview["recipients"] == ["Primary Carer", "Secondary Carers"]
    assert by_field(preview) == {
        "Primary Carer: subject": ("{{ school.settings.name }} enquiry", "Thanks for enquiring"),
        "Secondary Carers: subject": (
            "{{ school.settings.name }} enquiry",
            "Thanks for enquiring",
        ),
    }

    result = save(app, "Enquiry Parent", subject="Thanks for enquiring", signature="")

    assert result["applied"] is True
    writes = api.writes()
    assert [(method, path) for method, path, _ in writes] == [
        ("PUT", "email-templates/t1/"),
        ("PUT", "email-templates/t2/"),
    ]
    for _, _, body in writes:
        assert body["subject_template"] == "Thanks for enquiring"
        assert body["signature"] is None
        assert body["html_template"] == "<div>Dear {{ profile.parents_salutation }},</div>"
        assert body["attachments"] == [{"id": "att1", "attachment_file_name": "prospectus.pdf"}]


def test_recipient_picks_one_version(app: App, api: FakeApi) -> None:
    result = save(app, "Enquiry Parent", recipient="secondary carers", body_html="<div>Hello</div>")

    assert result["recipients"] == ["Secondary Carers"]
    assert by_field(result) == {
        "body_html": ("<div>Dear {{ profile.parents_salutation }},</div>", "<div>Hello</div>")
    }
    assert [path for _, path, _ in api.writes()] == ["email-templates/t2/"]


def test_a_new_template_goes_in_a_custom_group_made_for_it(app: App, api: FakeApi) -> None:
    preview = save(
        app,
        "Enquiry follow-up",
        apply=False,
        subject="Any questions?",
        body_html="<div>Dear {{ profile.parents_salutation }},</div>",
    )

    assert api.writes() == []
    assert (preview["action"], preview["kind"], preview["new_group"]) == (
        "create",
        "CUSTOM",
        "Custom",
    )
    assert by_field(preview) == {
        "name": (None, "Enquiry follow-up"),
        "group": (None, "Custom"),
        "subject": (None, "Any questions?"),
        "body_html": (None, "<div>Dear {{ profile.parents_salutation }},</div>"),
        "recipient": (None, "All Carers"),
    }

    save(
        app,
        "Enquiry follow-up",
        subject="Any questions?",
        body_html="<div>Dear {{ profile.parents_salutation }},</div>",
    )

    groups, created = api.writes()
    assert groups == (
        "PUT",
        "email-template-groups/batch_update/",
        [
            {"id": "g-enq", "name": "Enquiry"},
            {"id": "g-mkt", "name": "Marketing"},
            {"name": "Custom"},
        ],
    )
    assert created[:2] == ("POST", "email-templates/")
    assert created[2] == {
        "name": "Enquiry follow-up",
        "kind": "CUSTOM",
        "recipient_type": "CARERS",
        "group": "new-3",
        "subject_template": "Any questions?",
        "html_template": "<div>Dear {{ profile.parents_salutation }},</div>",
        "from_email": "",
        "staff_recipients": [],
        "staff_reply_to_type": "",
        "attachments": [],
        "signature": None,
        "is_base_render_needed": True,
        "is_single_email_per_recipient": False,
    }


def test_a_marketing_or_staff_template_gets_matching_defaults(app: App, api: FakeApi) -> None:
    save(app, "Open Day invite", subject="Join us", body_html="<p>Hi</p>", marketing=True)
    save(
        app,
        "Enquiry alert",
        subject="New enquiry",
        body_html="<p>Hi</p>",
        recipient="Staff",
        group="Enquiry",
        staff_recipients=["registrar@example.edu.au"],
    )

    marketing, staff = [body for _, _, body in api.writes()]
    assert (marketing["kind"], marketing["group"]) == ("MARKETING", "g-mkt")
    assert (staff["kind"], staff["group"], staff["recipient_type"]) == ("CUSTOM", "g-enq", "STAFF")
    assert staff["staff_reply_to_type"] == "PRIMARY_CARER"
    assert staff["staff_recipients"] == ["registrar@example.edu.au"]


@pytest.mark.parametrize(
    ("name", "options", "message"),
    [
        ("Welcome", {"subject": "Hi"}, "No email template called 'Welcome'. To create it"),
        (
            "Enquiry Parent",
            {"recipient": "All Carers", "subject": "Hi", "body_html": "<p>Hi</p>"},
            "'Enquiry Parent' has no All Carers version. Its versions: Primary Carer, Secondary",
        ),
        ("Welcome", {"recipient": "Payer", "subject": "Hi"}, "'Welcome' for Payer"),
        ("Enquiry Parent", {"group": " "}, "An email template must be in a group"),
        ("Enquiry Parent", {}, "Pass at least one thing to change"),
        ("Enquiry Parent", {"recipient": "Parents"}, "No recipient 'Parents'. Recipients: "),
        ("Enquiry Parent", {"signature": "Principal"}, "No email signature called 'Principal'"),
    ],
)
def test_a_template_change_is_refused_with_the_reason(
    app: App, api: FakeApi, name: str, options: dict, message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        save(app, name, **options)
    assert api.writes() == []


def test_an_archived_template_is_not_changed(app: App, api: FakeApi) -> None:
    for row in api.store["email-templates/"]:
        row["is_archived"] = row["name"] == "Tour reminder"

    with pytest.raises(ToolError, match="'Tour reminder' is archived. Bring it back"):
        save(app, "tour reminder", subject="Hi", body_html="<p>Hi</p>")
    assert api.writes() == []


def test_a_save_that_fails_part_way_says_what_went_through(app: App, api: FakeApi) -> None:
    api.refuse = {"email-templates/t2/"}

    with pytest.raises(ToolError) as error:
        save(app, "Enquiry Parent", subject="Thanks for enquiring")

    assert "Only part of this change was saved: 1 of 2 steps" in str(error.value)
    assert "Could not render" in str(error.value)
    assert [path for _, path, _ in api.writes()] == ["email-templates/t1/"]
    entry = json.loads((app.settings.data_dir / "changes.jsonl").read_text().splitlines()[-1])
    assert entry["partial"] == "1 of 2 steps"
    assert entry["snapshot"]


def test_a_new_group_is_reported_when_the_template_after_it_fails(app: App, api: FakeApi) -> None:
    api.refuse = {"email-templates/"}

    with pytest.raises(ToolError, match="Only part of this change was saved: 1 of 2 steps"):
        save(app, "Enquiry follow-up", subject="Hi", body_html="{% if %}")

    assert [path for _, path, _ in api.writes()] == ["email-template-groups/batch_update/"]


def test_a_save_refused_at_the_first_step_saves_nothing(app: App, api: FakeApi) -> None:
    api.refuse = {"email-templates/t1/"}

    with pytest.raises(ValidationError):
        save(app, "Enquiry Parent", subject="Thanks for enquiring")

    assert api.writes() == []
    assert not (app.settings.data_dir / "changes.jsonl").exists()


def test_a_signature_is_created_or_changed(app: App, api: FakeApi) -> None:
    preview = save_email_signature(app, "registrar", "<div>Kim Tan</div>", None, False)
    save_email_signature(app, "Registrar", None, "Head of Admissions", True)
    save_email_signature(app, "Principal", "<div>Dr Ng</div>", None, True)

    assert by_field(preview) == {"body_html": ("<div>Sam Lee</div>", "<div>Kim Tan</div>")}
    assert api.writes() == [
        (
            "PUT",
            "email-signatures/s1/",
            {"name": "Head of Admissions", "html_template": "<div>Sam Lee</div>"},
        ),
        ("POST", "email-signatures/", {"name": "Principal", "html_template": "<div>Dr Ng</div>"}),
    ]
    with pytest.raises(ToolError, match="No email signature called 'Bursar'"):
        save_email_signature(app, "Bursar", None, None, True)
