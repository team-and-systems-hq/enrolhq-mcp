import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support import FakeApi, by_field

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.interviews import (
    SETTING_KEYS,
    add_interview_availability,
    remove_interview_availability,
    save_interviewer,
    save_location,
    update_interview_settings,
)
from enrolhq_mcp.tools.read import get_setup

BLOCKS = "interview/availabilities/"


def read(app: App, area: str, name: str | None = None, full: bool = False) -> dict:
    return get_setup(app, area, None, None, None, None, full, None, name)["settings"]


def settings(app: App, apply: bool = True, **options: object) -> dict:
    values = {name: options.pop(name, None) for name in SETTING_KEYS}
    lists = {"booking_statuses": None, "interview_types": None, "rename_types": None, **options}
    return update_interview_settings(app, values, apply=apply, **lists)


def add(
    app: App, interviewer: str, dates: list[str], apply: bool = True, **options: object
) -> dict:
    arguments = {
        "start_time": "13:00",
        "end_time": "15:00",
        "location": None,
        "interview_types": ["Interview"],
        "online_meeting_link": None,
        "meeting_instructions_html": None,
        "interview_minutes": None,
        "parent_minutes": None,
    }
    return add_interview_availability(
        app, interviewer, dates, apply=apply, **{**arguments, **options}
    )


def test_the_settings_area_uses_plain_names(app: App) -> None:
    view = read(app, "interview_settings")

    assert view["interview_minutes"] == 30
    assert view["parent_minutes"] == 25
    assert view["book_from_days_before"] is None
    assert view["book_until_days_before"] == 5
    assert view["booking_statuses"] == ["Waiting Pool"]
    assert view["interview_types"] == [
        {"name": "Interview", "id": "y1", "in_use": True},
        {"name": "Scholarship interview", "id": "y2", "in_use": False},
    ]


def test_settings_change_and_keep_the_rest(app: App, api: FakeApi) -> None:
    preview = settings(app, apply=False, interview_minutes=45, booking_statuses=[])

    assert api.writes() == []
    assert by_field(preview) == {
        "interview_minutes": (30, 45),
        "booking_statuses": (["Waiting Pool"], []),
    }

    result = settings(app, interview_minutes=45, book_from_days_before=60, parent_reminder_hours=24)

    assert result["applied"] is True
    assert "reminder automation" in result["reminders"]
    ((method, path, body),) = api.writes()
    assert (method, path) == ("PUT", "interview/settings/")
    assert body["interview_duration_minutes"] == 45
    assert body["parents_interview_duration"] == 25
    assert body["allow_to_book_starting_from_x_days_before"] == 60
    assert body["parent_interview_reminder_hours"] == 24
    assert body["booking_allowed_statuses"] == [9]
    assert [row["name"] for row in body["interview_types"]] == [
        "Interview",
        "Scholarship interview",
    ]

    settings(app, book_from_days_before="no limit")
    assert api.writes()[-1][2]["allow_to_book_starting_from_x_days_before"] is None


def test_interview_types_are_added_renamed_and_removed(app: App, api: FakeApi) -> None:
    result = settings(
        app,
        rename_types={"interview": "Enrolment interview"},
        interview_types=["Enrolment interview", "Principal tour"],
    )

    assert by_field(result) == {
        "interview_types": (
            ["Interview", "Scholarship interview"],
            ["Enrolment interview", "Principal tour"],
        )
    }
    assert api.writes()[0][2]["interview_types"] == [
        {"id": "y1", "name": "Enrolment interview", "is_removable": False},
        {"name": "Principal tour"},
    ]


@pytest.mark.parametrize(
    "options, message",
    [
        ({"interview_types": ["Scholarship interview"]}, "cannot be removed"),
        ({"interview_types": []}, "cannot be removed"),
        ({"interview_types": ["Interview", "interview"]}, "same name"),
        ({"rename_types": {"Tour": "Visit"}}, "No interview type"),
        (
            {
                "rename_types": {
                    "Interview": "Scholarship interview",
                    "Scholarship interview": "Interview",
                }
            },
            "Rename that one first",
        ),
        ({"parent_minutes": 40}, "cannot be longer"),
        ({"book_from_days_before": 5}, "must be more than"),
        ({"booking_statuses": ["Alumni"]}, "No application status"),
        ({}, "at least one setting"),
    ],
)
def test_settings_that_cannot_be_saved_are_refused(
    app: App, api: FakeApi, options: dict, message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        settings(app, **options)
    assert api.writes() == []


def test_a_location_is_added_then_changed(app: App, api: FakeApi) -> None:
    assert read(app, "locations")["locations"] == [
        {
            "name": "Principal's Office",
            "campus": "Senior Campus",
            "directions": "Level 1, Admin Building",
            "has_image": False,
        }
    ]

    preview = save_location(app, "Library", "junior campus", "Ground floor", None, False)

    assert by_field(preview) == {
        "name": (None, "Library"),
        "campus": (None, "Junior Campus"),
        "directions": (None, "Ground floor"),
    }
    assert api.writes() == []

    save_location(app, "Library", "junior campus", "Ground floor", None, True)
    save_location(app, "principal's office", "", None, "Head's Office", True)

    assert api.writes() == [
        (
            "POST",
            "school-locations/",
            {"name": "Library", "campus": "c2", "hint_text": "Ground floor"},
        ),
        (
            "PUT",
            "school-locations/r1/",
            {
                "id": "r1",
                "name": "Head's Office",
                "hint_text": "Level 1, Admin Building",
                "campus": None,
            },
        ),
    ]
    with pytest.raises(ToolError, match="already called"):
        save_location(app, "Library", None, None, "Head's Office", True)


def test_an_interviewer_is_added_then_changed(app: App, api: FakeApi) -> None:
    assert read(app, "interviewers")["interviewers"][1] == {
        "name": "Sam Lee",
        "email": "sam@example.edu.au",
        "default_location": None,
        "hide_name_from_parents": True,
        "parents_can_book": False,
    }
    with pytest.raises(ToolError, match="needs an email"):
        save_interviewer(app, "Jo Park", None, None, None, None, None, True)
    with pytest.raises(ToolError, match="No location called"):
        save_interviewer(app, "Jo Park", "jo@example.edu.au", "Gym", None, None, None, True)

    preview = save_interviewer(
        app, "Jo Park", "jo@example.edu.au", "principal's office", None, None, None, False
    )
    assert by_field(preview) == {
        "name": (None, "Jo Park"),
        "email": (None, "jo@example.edu.au"),
        "default_location": (None, "Principal's Office"),
        "hide_name_from_parents": (None, False),
        "parents_can_book": (None, True),
    }

    save_interviewer(
        app, "Jo Park", "jo@example.edu.au", "principal's office", None, None, None, True
    )
    result = save_interviewer(
        app, "sam lee", None, "Principal's Office", False, True, "Sam Lee-Wu", True
    )

    assert by_field(result) == {
        "name": ("Sam Lee", "Sam Lee-Wu"),
        "default_location": (None, "Principal's Office"),
        "hide_name_from_parents": (True, False),
        "parents_can_book": (False, True),
    }
    created, changed = api.writes()
    assert created == (
        "POST",
        "interview/interviewers/",
        {
            "name": "Jo Park",
            "email": "jo@example.edu.au",
            "default_location": {"id": "r1"},
            "is_hide_interviewer_name": False,
            "is_interview_booking_enabled": True,
        },
    )
    assert changed[:2] == ("PUT", "interview/interviewers/i2/")
    assert changed[2]["name"] == "Sam Lee-Wu"
    assert changed[2]["email"] == "sam@example.edu.au"
    assert changed[2]["default_location"] == {"id": "r1"}
    with pytest.raises(ToolError, match="already called"):
        save_interviewer(app, "Kim Tan", None, None, None, None, "Jo Park", True)


def test_availability_lists_upcoming_times_by_interviewer(app: App) -> None:
    upcoming = read(app, "interview_availability")
    one = read(app, "interview_availability", name="sam lee")
    everything = read(app, "interview_availability", name="Kim Tan", full=True)

    assert upcoming["availability_count"] == 3
    assert upcoming["availability"][0] == {
        "interviewer": "Kim Tan",
        "date": "2099-03-02",
        "start": "09:00",
        "end": "12:00",
        "location": "Principal's Office",
        "interview_types": ["Interview"],
        "interview_minutes": 30,
        "parent_minutes": 25,
        "has_bookings": False,
    }
    assert [row["interviewer"] for row in one["availability"]] == ["Sam Lee"]
    assert sorted(row["date"] for row in everything["availability"]) == [
        "2001-01-01",
        "2099-03-02",
        "2099-03-03",
    ]


def test_one_block_is_added_per_date(app: App, api: FakeApi) -> None:
    dates = ["2099-03-09", "2099-03-02", "2099-03-09"]
    preview = add(app, "kim tan", dates, apply=False)

    assert api.writes() == []
    assert by_field(preview) == {
        "2099-03-02": (None, "13:00-15:00, 4 interviews"),
        "2099-03-09": (None, "13:00-15:00, 4 interviews"),
    }
    assert preview["location"] == "Principal's Office"
    assert preview["interviews_added"] == 8
    assert "as soon as they are saved" in preview["bookable"]

    result = add(app, "Kim Tan", dates, online_meeting_link="https://meet.example/kim")

    assert result["applied"] is True
    writes = api.writes()
    assert [(method, path, body["date"]) for method, path, body in writes] == [
        ("POST", BLOCKS, "2099-03-02"),
        ("POST", BLOCKS, "2099-03-09"),
    ]
    assert writes[0][2] == {
        "interviewer": "i1",
        "location": {"id": "r1"},
        "date": "2099-03-02",
        "start_time": {"HH": "13", "mm": "00"},
        "end_time": {"HH": "15", "mm": "00"},
        "types": ["y1"],
        "interview_duration_minutes": 30,
        "parents_interview_duration": 25,
        "online_meeting_link": "https://meet.example/kim",
        "meeting_instructions": "",
    }


def test_a_block_can_take_its_own_lengths_and_location(app: App, api: FakeApi) -> None:
    save_location(app, "Library", None, None, None, True)
    result = add(
        app,
        "Sam Lee",
        ["2099-04-01"],
        location="library",
        interview_types=["Scholarship interview", "Interview"],
        interview_minutes=60,
        parent_minutes=45,
    )

    assert by_field(result) == {"2099-04-01": (None, "13:00-15:00, 2 interviews")}
    assert "bookable" not in result
    body = api.writes()[-1][2]
    assert body["location"] == {"id": "new-2"}
    assert body["types"] == ["y2", "y1"]
    assert (body["interview_duration_minutes"], body["parents_interview_duration"]) == (60, 45)


@pytest.mark.parametrize(
    "interviewer, dates, options, message",
    [
        ("Kim Tan", ["2099-03-02"], {"start_time": "11:30"}, "overlaps: 2099-03-02 09:00-12:00"),
        ("Sam Lee", ["2099-04-01"], {}, "has no default location"),
        ("Kim Tan", ["2099-04-01"], {"interview_types": None}, "Name the interview types"),
        ("Kim Tan", ["2099-04-01"], {"interview_types": ["Tour"]}, "No interview type"),
        ("Kim Tan", ["2099-04-01"], {"end_time": "13:20"}, "shorter than one interview"),
        ("Kim Tan", ["2099-04-01"], {"end_time": "12:00"}, "must be after"),
        ("Kim Tan", ["2099-04-01"], {"parent_minutes": 40}, "cannot be longer"),
        ("Kim Tan", ["1 April"], {}, "is not a date"),
        ("Kim Tan", [], {}, "at least one date"),
        ("Jo Park", ["2099-04-01"], {}, "No interviewer called"),
    ],
)
def test_availability_that_cannot_be_added_is_refused(
    app: App, api: FakeApi, interviewer: str, dates: list[str], options: dict, message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        add(app, interviewer, dates, **options)
    assert api.writes() == []


def test_a_block_next_to_another_does_not_overlap(app: App, api: FakeApi) -> None:
    add(app, "Kim Tan", ["2099-03-02"], start_time="12:00", end_time="13:00")

    assert len(api.writes()) == 1


def test_removing_availability_leaves_booked_times_alone(app: App, api: FakeApi) -> None:
    with pytest.raises(ToolError, match="interviews booked: 2099-03-03 09:00-12:00"):
        remove_interview_availability(app, "Kim Tan", ["2099-03-02", "2099-03-03"], True)
    with pytest.raises(ToolError, match="no availability"):
        remove_interview_availability(app, "Kim Tan", ["2099-05-01"], True)
    assert api.writes() == []

    preview = remove_interview_availability(app, "kim tan", ["2099-03-02"], False)

    assert by_field(preview) == {"2099-03-02 09:00-12:00": ("available", None)}
    assert api.writes() == []

    remove_interview_availability(app, "Kim Tan", ["2099-03-02"], True)

    assert api.writes() == [("DELETE", f"{BLOCKS}v1/", None)]
    assert [row["id"] for row in api.store[BLOCKS]] == ["v2", "v3", "v0"]


def test_a_failure_part_way_reports_what_was_saved(app: App, api: FakeApi) -> None:
    original = api.post
    calls = []

    def post(url: str, json: object = None, **kwargs: object) -> object:
        calls.append(url)
        if len(calls) == 2:
            api.refuse.add(BLOCKS)
        return original(url, json=json, **kwargs)

    api.post = post
    with pytest.raises(ToolError, match="1 of 2 steps"):
        add(app, "Kim Tan", ["2099-06-01", "2099-06-02"])
    assert [body["date"] for _, _, body in api.writes()] == ["2099-06-01"]
