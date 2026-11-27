import re
import threading
from collections.abc import Callable
from functools import cached_property
from typing import Any

from enrolhq.resources.email_templates import RECIPIENT_TYPES
from mcp.server.mcpserver.exceptions import ToolError

from ..api import App, choices, grade_label

NUMBER = re.compile(r"-?\d+")
GROUP_LOCK = threading.Lock()


def same(left: Any, right: Any) -> bool:
    return str(left or "").strip().lower() == str(right or "").strip().lower()


def recipient_label(code: Any) -> str:
    return RECIPIENT_TYPES.get(code, str(code))


def recipient_code(text: str) -> str:
    for code, label in RECIPIENT_TYPES.items():
        if same(text, code) or same(text, label):
            return code
    raise ToolError(f"No recipient {text!r}. Recipients: {', '.join(RECIPIENT_TYPES.values())}.")


def new_group(body: dict[str, Any]) -> str | None:
    group = body.get("group")
    return group[1] if isinstance(group, tuple) else None


def group_note(body: dict[str, Any]) -> dict[str, str]:
    name = new_group(body)
    return {} if name is None else {"new_group": name}


class GroupStep:
    def __init__(self, body: dict[str, Any], ensure: Callable[[str], dict[str, Any]]) -> None:
        self.name = new_group(body)
        self.ensure = ensure
        self.id: Any = None

    def steps(self) -> list[Callable[[], Any]]:
        return [] if self.name is None else [self.create]

    def create(self) -> None:
        with GROUP_LOCK:
            self.id = self.ensure(str(self.name))["id"]

    def fill(self, body: dict[str, Any]) -> dict[str, Any]:
        return body if new_group(body) is None else {**body, "group": self.id}


class Names:
    def __init__(self, app: App) -> None:
        self.client = app.client

    @cached_property
    def status_rows(self) -> list[dict[str, Any]]:
        return self.client.reference_data.application_status_settings()

    @cached_property
    def statuses(self) -> dict[Any, str]:
        return {
            row.get("application_status"): row.get("status_label")
            or row.get("default_status_label")
            for row in self.status_rows
        }

    def status_id(self, label: str) -> int:
        for status, own in self.statuses.items():
            if label.strip() and same(label, own):
                return status
        for row in self.status_rows:
            if label.strip() and same(label, row.get("default_status_label")):
                return row["application_status"]
        raise ToolError(
            f"No application status called {label!r}. Statuses: {choices(self.statuses.values())}."
        )

    @cached_property
    def grade_rows(self) -> list[dict[str, Any]]:
        return self.client.entry_grade_settings.get().get("entry_grade_settings", [])

    @cached_property
    def grades(self) -> dict[Any, str]:
        return {row.get("entry_grade"): grade_label(row) for row in self.grade_rows}

    def grade_id(self, wanted: str | int) -> int:
        text = str(wanted).strip()
        for row in self.grade_rows:
            if NUMBER.fullmatch(text) and row.get("entry_grade") == int(text):
                return row["entry_grade"]
        for grade, own in self.grades.items():
            if text and same(text, own):
                return grade
        for row in self.grade_rows:
            if text and same(text, row.get("default_label")):
                return row["entry_grade"]
        raise ToolError(
            f"No year level {wanted!r}. Year levels: {', '.join(self.grades.values())}."
        )

    @cached_property
    def campuses(self) -> dict[Any, str]:
        return {row.get("id"): row.get("name") for row in self.client.campuses.list()}

    @cached_property
    def kinds(self) -> dict[Any, str]:
        kinds = self.client.event_settings.get().get("event_kind_options", [])
        return {kind.get("id"): kind.get("label") for kind in kinds}

    @cached_property
    def forms(self) -> dict[Any, str]:
        return {row.get("id"): row.get("title") for row in self.client.forms.list(page_size=1000)}

    @cached_property
    def templates(self) -> list[dict[str, Any]]:
        return list(self.client.email_templates.list(page_size=1000))

    @cached_property
    def template_names(self) -> dict[Any, str]:
        return {row.get("id"): row.get("name") for row in self.templates}

    @cached_property
    def template_groups(self) -> dict[Any, str]:
        return {row.get("id"): row.get("name") for row in self.client.email_templates.groups()}

    @cached_property
    def signatures(self) -> dict[Any, str]:
        return {row.get("id"): row.get("name") for row in self.client.email_templates.signatures()}

    @cached_property
    def automation_groups(self) -> dict[Any, str]:
        return {row.get("id"): row.get("name") for row in self.client.automations.groups()}

    @cached_property
    def event_codes(self) -> dict[str, Any]:
        return self.client.automations.event_codes()

    @cached_property
    def events(self) -> dict[str, str]:
        return {code: label for code, label in self.event_codes.get("choices", [])}

    @cached_property
    def interview_settings(self) -> dict[str, Any]:
        return self.client.interviews.get_settings()

    @cached_property
    def interview_types(self) -> dict[Any, str]:
        rows = self.interview_settings.get("interview_types") or []
        return {row.get("id"): row.get("name") for row in rows}

    @cached_property
    def location_rows(self) -> list[dict[str, Any]]:
        return self.client.interviews.locations()

    @cached_property
    def locations(self) -> dict[Any, str]:
        return {row.get("id"): row.get("name") for row in self.location_rows}

    @cached_property
    def interviewer_rows(self) -> list[dict[str, Any]]:
        return self.client.interviews.interviewers()

    @cached_property
    def interviewers(self) -> dict[Any, str]:
        return {row.get("id"): row.get("name") for row in self.interviewer_rows}

    def interviewer(self, name: str) -> dict[str, Any] | None:
        rows = [row for row in self.interviewer_rows if same(name, row.get("name"))]
        if len(rows) > 1:
            raise ToolError(
                f"{len(rows)} interviewers are called {name!r}. Rename them in EnrolHQ so "
                "each name is used once, then try again."
            )
        return rows[0] if rows else None

    def id_for(self, lookup: dict[Any, str], name: str, what: str) -> Any:
        for key, label in lookup.items():
            if same(name, label):
                return key
        raise ToolError(f"No {what} called {name!r}. Choices: {choices(lookup.values())}.")

    def group_id(self, lookup: dict[Any, str], name: str) -> Any:
        for key, label in lookup.items():
            if same(name, label):
                return key
        key = ("new", name.strip())
        lookup[key] = name.strip()
        return key

    def template_ids(self, name: str) -> list[Any]:
        ids = [
            row.get("id")
            for row in self.templates
            if same(name, row.get("name")) and not row.get("is_archived")
        ]
        if not ids:
            raise ToolError(
                f"No email template called {name!r}. Read the email_templates area for the names."
            )
        return ids

    def needs(self, code: str) -> str | None:
        codes = self.event_codes
        if code not in codes.get("complex", []):
            return None
        if code in codes.get("custom_form", []):
            return "form"
        if code in codes.get("event_booking", []):
            return "event_kind"
        return "detail_id"

    def event_view(self, code: str) -> dict[str, Any]:
        name, _, detail = str(code).partition(":")
        view: dict[str, Any] = {"event": self.events.get(name, name)}
        key = self.needs(name)
        if not detail or key is None:
            return view
        if key == "detail_id":
            view[key] = detail
            return view
        names = self.forms if key == "form" else self.kinds
        view[key] = names.get(detail)
        if detail not in names:
            view["missing_id"] = detail
        return view

    def event_code(
        self, event: str, event_kind: str | None, form: str | None, detail_id: str | None
    ) -> str:
        code = next(
            (
                code
                for code, label in self.events.items()
                if same(event, code) or same(event, label)
            ),
            None,
        )
        if code is None:
            raise ToolError(
                f"No event called {event!r}. Read the automation_events area for the choices."
            )
        label = self.events[code]
        key = self.needs(code)
        given = {"event_kind": event_kind, "form": form, "detail_id": detail_id}
        extra = [name for name, value in given.items() if value and name != key]
        if extra:
            raise ToolError(f"{label!r} does not take {' or '.join(extra)}.")
        if key is None:
            return code
        if not given[key]:
            raise ToolError(f"{label!r} needs {key}: read the automation_events area.")
        if key == "form":
            return f"{code}:{self.id_for(self.forms, form or '', 'form')}"
        if key == "event_kind":
            return f"{code}:{self.id_for(self.kinds, event_kind or '', 'event kind')}"
        return f"{code}:{detail_id}"
