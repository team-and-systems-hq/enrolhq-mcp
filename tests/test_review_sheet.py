import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support import FakeApi, by_field

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.read import get_setup
from enrolhq_mcp.tools.review_sheet import (
    QuestionInput,
    save_interview_questions,
    update_interview_pdf,
)

SECTIONS = "interview/questions/sections/"


def read(app: App, area: str) -> dict:
    return get_setup(app, area, None, None, None, None, False)["settings"]


def save(app: App, section: str, apply: bool = True, **options: object) -> dict:
    arguments = {
        "questions": None,
        "only_year_levels": None,
        "only_campuses": None,
        "position": None,
        "new_name": None,
        "remove": False,
        **options,
    }
    if arguments["questions"] is not None:
        arguments["questions"] = [QuestionInput(**item) for item in arguments["questions"]]
    return save_interview_questions(app, section, apply=apply, **arguments)


def test_the_questions_area_lists_sections_in_order(app: App) -> None:
    sections = read(app, "interview_questions")["sections"]

    assert sections == [
        {
            "section": "Interview Comments",
            "questions": [
                {"question": "1. Academic", "lines": 4, "underline": True},
                {"question": "2. Family", "lines": 4, "underline": True},
            ],
            "only_year_levels": [],
            "only_campuses": [],
            "managed_in_enrolhq": {"only_attendance_types": 1},
        },
        {
            "section": "Boarding",
            "questions": [{"question": "Readiness", "lines": 2, "underline": False}],
            "only_year_levels": ["Year 7"],
            "only_campuses": ["Senior Campus"],
        },
    ]


def test_a_section_is_added_after_the_others(app: App, api: FakeApi) -> None:
    questions = [{"question": "Why this school?"}, {"question": "Interests", "lines": 2}]
    preview = save(app, "Family", apply=False, questions=questions, only_year_levels=["Form 2"])

    assert api.writes() == []
    assert by_field(preview) == {
        "section": (None, "Family"),
        "questions": (
            None,
            [
                {"question": "Why this school?", "lines": 4, "underline": True},
                {"question": "Interests", "lines": 2, "underline": True},
            ],
        ),
        "only_year_levels": (None, ["Form 2"]),
    }

    save(app, "Family", questions=questions, only_year_levels=["Form 2"])

    ((method, path, body),) = api.writes()
    assert (method, path) == ("POST", SECTIONS)
    assert body["position"] is None
    assert body["allowed_entry_grades"] == [8]
    assert [(row["label"], row["position"]) for row in body["questions"]] == [
        ("Why this school?", 1),
        ("Interests", 2),
    ]


def test_a_section_is_changed_and_keeps_the_rest(app: App, api: FakeApi) -> None:
    result = save(
        app,
        "interview comments",
        questions=[{"question": "2. Family"}, {"question": "3. Pastoral", "underline": False}],
        new_name="Comments",
        position=2,
    )

    assert by_field(result) == {
        "section": ("Interview Comments", "Comments"),
        "questions": (
            [
                {"question": "1. Academic", "lines": 4, "underline": True},
                {"question": "2. Family", "lines": 4, "underline": True},
            ],
            [
                {"question": "2. Family", "lines": 4, "underline": True},
                {"question": "3. Pastoral", "lines": 4, "underline": False},
            ],
        ),
        "position": (1, 2),
    }
    ((method, path, body),) = api.writes()
    assert (method, path) == ("PUT", f"{SECTIONS}q1/")
    assert (body["label"], body["position"]) == ("Comments", 2)
    assert body["allowed_attendance_types"] == ["a1"]
    assert [row["label"] for row in body["questions"]] == ["2. Family", "3. Pastoral"]


def test_filters_change_without_touching_the_questions(app: App, api: FakeApi) -> None:
    save(app, "Boarding", only_year_levels=[], only_campuses=["Junior Campus"])

    body = api.writes()[0][2]
    assert (body["allowed_entry_grades"], body["allowed_campuses"]) == ([], ["c2"])
    assert [row["label"] for row in body["questions"]] == ["Readiness"]


def test_a_section_is_removed(app: App, api: FakeApi) -> None:
    preview = save(app, "boarding", apply=False, remove=True)

    assert by_field(preview) == {"Boarding": ("1 question", None)}
    assert api.writes() == []

    save(app, "Boarding", remove=True)

    assert api.writes() == [("DELETE", f"{SECTIONS}q2/", None)]


@pytest.mark.parametrize(
    "section, options, message",
    [
        ("Family", {}, "at least one question"),
        ("Family", {"questions": []}, "at least one question"),
        ("Family", {"new_name": "Home"}, "to rename or move"),
        ("Family", {"remove": True}, "to remove"),
        ("Boarding", {"remove": True, "position": 1}, "only its name and remove"),
        ("Boarding", {"questions": []}, "pass remove"),
        ("Boarding", {"new_name": "interview comments"}, "already called"),
        ("Boarding", {"position": 3}, "from 1 to 2"),
        ("Boarding", {"questions": [{"question": " "}]}, "needs wording"),
        ("Boarding", {"only_year_levels": ["Year 99"]}, "No year level"),
        ("Boarding", {}, "at least one thing"),
    ],
)
def test_question_changes_that_cannot_be_made_are_refused(
    app: App, api: FakeApi, section: str, options: dict, message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        save(app, section, **options)
    assert api.writes() == []


def test_the_pdf_area_names_each_part(app: App) -> None:
    view = read(app, "interview_pdf")

    assert view["title"] == "Interview Review"
    assert view["show"] == {
        "avatar": True,
        "medical_data": True,
        "uploaded_documents": False,
        "interview_questions_page_break": True,
    }


def test_the_pdf_title_and_parts_change(app: App, api: FakeApi) -> None:
    show = {"medical_data": False, "interview_questions_page_break": False}
    preview = update_interview_pdf(app, " Enrolment Interview ", show, False)

    assert api.writes() == []
    assert by_field(preview) == {
        "title": ("Interview Review", "Enrolment Interview"),
        "show.medical_data": (True, False),
        "show.interview_questions_page_break": (True, False),
    }

    update_interview_pdf(app, "Enrolment Interview", show, True)

    assert api.writes() == [
        (
            "PUT",
            "interview/pdf-settings/",
            {
                "pdf_settings": {
                    "title": "Enrolment Interview",
                    "is_avatar_visible": True,
                    "is_medical_data_visible": False,
                    "is_uploaded_documents_visible": False,
                    "is_interview_questions_page_break_enabled": False,
                }
            },
        )
    ]


@pytest.mark.parametrize(
    "title, show, message",
    [
        (None, None, "Pass a title"),
        (" ", None, "1 to 100 characters"),
        (None, {"photo": False}, "No part called"),
    ],
)
def test_pdf_changes_that_cannot_be_made_are_refused(
    app: App, api: FakeApi, title: str | None, show: dict | None, message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        update_interview_pdf(app, title, show, True)
    assert api.writes() == []
