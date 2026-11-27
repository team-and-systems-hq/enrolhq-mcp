from collections.abc import Callable
from typing import Annotated, Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from ..api import App, choices
from ..changes import APPLY, change, created, diff, finish
from .names import Names, same

PAGE_BREAK = "interview_questions_page_break"
PAGE_BREAK_KEY = "is_interview_questions_page_break_enabled"
LABEL_LIMIT = 255
TITLE_LIMIT = 100


class QuestionInput(BaseModel):
    question: str = Field(description="The question or heading as it is printed.")
    lines: int = Field(default=4, ge=0, le=10, description="Blank lines left for the answer.")
    underline: bool = Field(default=True, description="False leaves the answer lines unruled.")


def section_view(names: Names, row: dict[str, Any]) -> dict[str, Any]:
    return {
        "section": row.get("label"),
        "questions": [
            {
                "question": item.get("label"),
                "lines": item.get("lines_for_answer"),
                "underline": bool(item.get("is_underline_shown")),
            }
            for item in row.get("questions") or []
        ],
        "only_year_levels": [
            names.grades.get(grade, grade) for grade in row.get("allowed_entry_grades") or []
        ],
        "only_campuses": [
            names.campuses.get(campus, campus) for campus in row.get("allowed_campuses") or []
        ],
    }


def managed_in_enrolhq(row: dict[str, Any]) -> dict[str, int]:
    parts = {
        "only_attendance_types": len(row.get("allowed_attendance_types") or []),
        "only_custom_category_options": len(row.get("allowed_custom_categories_options") or []),
    }
    return {key: value for key, value in parts.items() if value}


def interview_questions(app: App) -> dict[str, Any]:
    names = Names(app)
    sections = []
    for row in app.client.interviews.question_sections():
        view = section_view(names, row)
        extras = managed_in_enrolhq(row)
        if extras:
            view["managed_in_enrolhq"] = extras
        sections.append(view)
    return {
        "sections": sections,
        "note": "Sections are printed on the interview review sheet in this order. Empty "
        "only_year_levels and only_campuses mean every student.",
    }


def find_section(rows: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    found = [row for row in rows if same(name, row.get("label"))]
    if len(found) > 1:
        raise ToolError(
            f"{len(found)} sections are called {name!r}. Rename them in EnrolHQ so each name "
            "is used once, then try again."
        )
    return found[0] if found else None


def question_rows(questions: list[QuestionInput]) -> list[dict[str, Any]]:
    rows = []
    for item in questions:
        label = item.question.strip()
        if not label or len(label) > LABEL_LIMIT:
            raise ToolError(f"A question needs wording of 1 to {LABEL_LIMIT} characters.")
        rows.append(
            {"label": label, "lines_for_answer": item.lines, "is_underline_shown": item.underline}
        )
    return rows


def save_interview_questions(
    app: App,
    section: str,
    questions: list[QuestionInput] | None,
    only_year_levels: list[str | int] | None,
    only_campuses: list[str] | None,
    position: int | None,
    new_name: str | None,
    remove: bool,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    names = Names(app)
    section = section.strip()
    if not section:
        raise ToolError("Give the section a name.")
    rows = client.interviews.question_sections()
    row = find_section(rows, section)
    given = (questions, only_year_levels, only_campuses, position, new_name)
    if remove:
        if row is None:
            raise ToolError(f"No section called {section!r} to remove.")
        if any(value is not None for value in given):
            raise ToolError("To remove a section, pass only its name and remove.")
        count = len(row.get("questions") or [])
        return finish(
            app,
            tool="enrolhq_save_interview_questions",
            changes=change(row.get("label"), f"{count} question{'s' if count != 1 else ''}", None),
            apply=apply,
            snapshot=row,
            extra={"section": row.get("label"), "removed": True},
            write=lambda: client.interviews.delete_question_section(row["id"]),
        )
    changes: dict[str, Any] = {}
    if questions is not None:
        changes["questions"] = question_rows(questions)
    if only_year_levels is not None:
        changes["allowed_entry_grades"] = [names.grade_id(level) for level in only_year_levels]
    if only_campuses is not None:
        changes["allowed_campuses"] = [
            names.id_for(names.campuses, campus, "campus") for campus in only_campuses
        ]
    if row is None:
        if new_name is not None or position is not None:
            raise ToolError(f"No section called {section!r} to rename or move.")
        if not changes.get("questions"):
            raise ToolError("A new section needs at least one question.")
        body = {"label": section, **changes}
        return finish(
            app,
            tool="enrolhq_save_interview_questions",
            changes=created(section_view(names, body)),
            apply=apply,
            extra={"section": section, "new": True},
            write=lambda: client.interviews.create_question_section(
                section,
                body["questions"],
                allowed_entry_grades=body.get("allowed_entry_grades"),
                allowed_campuses=body.get("allowed_campuses"),
            ),
        )
    if questions is not None and not changes["questions"]:
        raise ToolError("A section needs at least one question. To drop it, pass remove.")
    if new_name is not None:
        if not new_name.strip() or len(new_name.strip()) > LABEL_LIMIT:
            raise ToolError(f"A section name is 1 to {LABEL_LIMIT} characters.")
        other = find_section(rows, new_name)
        if other is not None and other["id"] != row["id"]:
            raise ToolError(f"Another section is already called {new_name.strip()!r}.")
        changes["label"] = new_name.strip()
    if position is not None:
        if not 1 <= position <= len(rows):
            raise ToolError(f"position is from 1 to {len(rows)}.")
        changes["position"] = position
    if not changes:
        raise ToolError("Pass at least one thing to change, such as questions.")
    after = {**row, **changes}
    return finish(
        app,
        tool="enrolhq_save_interview_questions",
        changes=[
            *diff(section_view(names, row), section_view(names, after)),
            *change("position", row.get("position"), after.get("position")),
        ],
        apply=apply,
        snapshot=row,
        extra={"section": row.get("label"), "new": False},
        write=lambda: client.interviews.update_question_section(row["id"], changes),
    )


def pdf_keys(settings: dict[str, Any]) -> dict[str, str]:
    keys = {}
    for key in settings:
        if key == PAGE_BREAK_KEY:
            keys[PAGE_BREAK] = key
        elif key.startswith("is_") and key.endswith("_visible"):
            keys[key.removeprefix("is_").removesuffix("_visible")] = key
    return keys


def pdf_view(settings: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": settings.get("title"),
        "show": {name: bool(settings.get(key)) for name, key in pdf_keys(settings).items()},
    }


def interview_pdf(app: App) -> dict[str, Any]:
    data = app.client.interviews.get_pdf_settings()
    return {
        **pdf_view(data.get("pdf_settings") or data.get("default_pdf_settings") or {}),
        "note": "show lists each part of the interview review sheet and whether it is "
        f"printed. {PAGE_BREAK} starts the questions on a new page.",
    }


def update_interview_pdf(
    app: App, title: str | None, show: dict[str, bool] | None, apply: bool
) -> dict[str, Any]:
    client = app.client
    before = client.interviews.get_pdf_settings().get("pdf_settings")
    if before is None:
        raise ToolError(
            "This school has no interview PDF settings saved yet. Open Interviews, PDF "
            "Settings in EnrolHQ and save once, then try again."
        )
    if title is None and not show:
        raise ToolError("Pass a title, parts to show or hide, or both.")
    keys = pdf_keys(before)
    changes: dict[str, Any] = {}
    if title is not None:
        if not title.strip() or len(title.strip()) > TITLE_LIMIT:
            raise ToolError(f"The title is 1 to {TITLE_LIMIT} characters.")
        changes["title"] = title.strip()
    for name, visible in (show or {}).items():
        if name not in keys:
            raise ToolError(f"No part called {name!r}. Parts: {choices(keys)}.")
        changes[keys[name]] = visible
    after = {**before, **changes}
    return finish(
        app,
        tool="enrolhq_update_interview_pdf",
        changes=diff(pdf_view(before), pdf_view(after)),
        apply=apply,
        snapshot=before,
        write=lambda: client.interviews.update_pdf_settings(changes),
    )


def register(add: Callable[..., None], app: App) -> None:
    def enrolhq_save_interview_questions(
        section: Annotated[
            str, Field(description="The section's name, such as Interview Comments.")
        ],
        questions: Annotated[
            list[QuestionInput] | None,
            Field(description="Every question in the section, in order. Replaces the list."),
        ] = None,
        only_year_levels: Annotated[
            list[str | int] | None,
            Field(description="Print the section only for these year levels. Empty means all."),
        ] = None,
        only_campuses: Annotated[
            list[str] | None,
            Field(description="Print the section only for these campuses. Empty means all."),
        ] = None,
        position: Annotated[
            int | None,
            Field(ge=1, description="Move an existing section to this place, counting from 1."),
        ] = None,
        new_name: Annotated[
            str | None, Field(description="Rename an existing section to this.")
        ] = None,
        remove: Annotated[
            bool, Field(description="True removes the section and its questions.")
        ] = False,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return save_interview_questions(
            app,
            section,
            questions,
            only_year_levels,
            only_campuses,
            position,
            new_name,
            remove,
            apply,
        )

    def enrolhq_update_interview_pdf(
        title: Annotated[
            str | None, Field(description="The heading printed at the top of the sheet.")
        ] = None,
        show: Annotated[
            dict[str, bool] | None,
            Field(
                description="Parts of the sheet to show (true) or hide (false), named as the "
                'interview_pdf area lists them, for example {"medical_data": false}.'
            ),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return update_interview_pdf(app, title, show, apply)

    add(enrolhq_save_interview_questions, read_only=False)
    add(enrolhq_update_interview_pdf, read_only=False)
