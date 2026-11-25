import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support import FakeApi, by_field

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.events import SessionInput, save_event


def tour(date: str, capacity: int = 20) -> SessionInput:
    return SessionInput(
        name="Morning tour", date=date, start_time="9:30", end_time="10:30", capacity=capacity
    )


def save(app: App, sessions: list[SessionInput], apply: bool, **details: object) -> dict:
    arguments = {
        "campus": None,
        "description": None,
        "location": None,
        "attendees_limit_per_booking": None,
    }
    return save_event(
        app, "Principal's Tour", "open day", sessions, apply=apply, **{**arguments, **details}
    )


def existing_event() -> dict:
    return {
        "id": "e1",
        "name": "Principal's Tour",
        "kind": "k1",
        "campus": "c1",
        "slug": "principals-tour",
        "after_submit_settings": None,
        "description": "<p>Old</p>",
        "sessions": [
            {
                "id": "s0",
                "name": "Earlier tour",
                "date": "2027-01-26",
                "start_time": {"HH": "09", "mm": "30"},
                "end_time": {"HH": "10", "mm": "30"},
                "capacity": 20,
                "registrations_limit": None,
            },
            {
                "id": "s1",
                "name": "Morning tour",
                "date": "2027-02-02",
                "start_time": {"HH": "09", "mm": "30"},
                "end_time": {"HH": "10", "mm": "30"},
                "capacity": 20,
                "registrations_limit": None,
            },
        ],
    }


def test_a_new_event_is_created_with_ids_and_time_objects(app: App, api: FakeApi) -> None:
    result = save(
        app, [tour("2027-02-02")], True, description="<p>Tour</p>", attendees_limit_per_booking=4
    )

    method, path, body = api.writes()[0]
    assert result["action"] == "create"
    assert result["kind"] == "Open Day"
    assert result["campus"] == "Senior Campus"
    assert by_field(result) == {
        "event": (None, "Principal's Tour"),
        "sessions_added": ([], ["2027-02-02 09:30 Morning tour (capacity 20)"]),
    }
    assert (method, path) == ("POST", "staff-events/")
    assert body["kind"] == "k1"
    assert body["campus"] == "c1"
    assert body["slug"] == ""
    assert body["after_submit_settings"] is None
    assert body["description"] == "<p>Tour</p>"
    assert body["attendees_limit_per_booking"] == 4
    assert "location" not in body
    assert body["sessions"] == [
        {
            "name": "Morning tour",
            "date": "2027-02-02",
            "start_time": {"HH": "09", "mm": "30"},
            "end_time": {"HH": "10", "mm": "30"},
            "capacity": 20,
            "registrations_limit": None,
            "is_session_enabled": True,
        }
    ]


def test_an_existing_event_keeps_its_sessions(app: App, api: FakeApi) -> None:
    api.store["staff-events/"].append(existing_event())

    result = save(
        app,
        [tour("2027-02-02", capacity=30), tour("2027-02-09")],
        True,
        campus="Junior Campus",
        description="<p>New</p>",
    )

    method, path, body = api.writes()[0]
    sessions = {session.get("id"): session for session in body["sessions"]}
    assert result["action"] == "update"
    assert result["sessions_kept"] == 2
    assert by_field(result) == {
        "campus": ("c1", "c2"),
        "description": ("<p>Old</p>", "<p>New</p>"),
        "sessions_added": ([], ["2027-02-09 09:30 Morning tour (capacity 20)"]),
        "sessions_updated": ([], ["2027-02-02 09:30 Morning tour (capacity 30)"]),
    }
    assert (method, path) == ("PUT", "staff-events/e1/")
    assert body["slug"] == "principals-tour"
    assert set(sessions) == {"s0", "s1", None}
    assert sessions["s1"]["capacity"] == 30
    assert sessions["s0"]["name"] == "Earlier tour"
    assert sessions[None]["date"] == "2027-02-09"


def test_saving_the_same_event_twice_changes_nothing(app: App, api: FakeApi) -> None:
    api.store["staff-events/"].append(existing_event())

    result = save(app, [tour("2027-02-02")], True)

    assert result["applied"] is False
    assert result["changes"] == []
    assert api.writes() == []


def test_an_event_needs_a_known_kind_a_session_and_real_dates(app: App, api: FakeApi) -> None:
    with pytest.raises(ToolError, match="No event kind called 'School Tour'. Kinds: Open Day"):
        save_event(app, "Tour", "School Tour", [tour("2027-02-02")], None, None, None, None, True)
    with pytest.raises(ToolError, match="needs at least one session"):
        save(app, [], True)
    with pytest.raises(ToolError, match="Session date '02/02/2027' must be YYYY-MM-DD"):
        save(app, [tour("02/02/2027")], True)
    with pytest.raises(ToolError, match="Session 'Tour': times must be HH:MM"):
        save(
            app, [SessionInput(name="Tour", date="2027-02-02", start_time="9am", capacity=5)], True
        )

    assert api.writes() == []
