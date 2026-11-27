import pytest
from mcp.server.mcpserver.exceptions import ToolError
from pytest_mock import MockerFixture
from support import FakeApi, availability, by_field, slot

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.bookings import (
    book_interview,
    cancel_interview_booking,
    get_student_interviews,
)

ASSIGN = "applications-list/bulk_add_interview/"
AVA = {"name": "Ava Chen", "stage": "Waiting Pool", "year_level": "Year 7", "entry_year": 2027}


def automation(
    name: str, code: str, active: bool = True, delay: int = 0, **actions: object
) -> dict:
    return {
        "id": name,
        "name": name,
        "email_templates": ["t4"],
        "trigger": {"is_active": active, "delay_hours": delay, "trigger_event_codes": [code]},
        **actions,
    }


def interviews_of(app: App, student: str, from_date: str | None = None) -> dict:
    return get_student_interviews(app, student, from_date)


def book(app: App, student: str, date: str, start: str, apply: bool = True, **options: str) -> dict:
    arguments = {"interview_type": "Interview", "interviewer": None, **options}
    return book_interview(app, student, date, start, apply=apply, **arguments)


def test_a_student_with_no_interview_is_pointed_at_booking(app: App) -> None:
    result = interviews_of(app, "ava chen")

    assert result["student"] == AVA
    assert result["interviews"] == []
    assert "enrolhq_book_interview" in result["note"]


def test_a_booked_interview_and_open_times_are_shown(app: App, api: FakeApi) -> None:
    booked = interviews_of(app, "Ben Ortiz")

    assert booked["interviews"] == [
        {
            "interview_type": "Interview",
            "interviewer": None,
            "completed": False,
            "booking": {
                "date": "2099-03-03",
                "start": "09:00",
                "end": "09:25",
                "interviewer": "Kim Tan",
                "location": "Principal's Office",
            },
        }
    ]

    cancel_interview_booking(app, "Ben Ortiz", None, True)
    waiting = interviews_of(app, "Ben Ortiz")["interviews"][0]

    assert waiting["booking"] is None
    assert [(slot["date"], slot["start"], slot["end"]) for slot in waiting["open_times"]] == [
        ("2099-03-02", "09:00", "09:25"),
        ("2099-03-02", "09:30", "09:55"),
        ("2099-03-03", "09:00", "09:25"),
        ("2099-03-03", "09:30", "09:55"),
    ]
    assert waiting["open_times"][0]["interviewer"] == "Kim Tan"
    assert "interviewer_id" not in waiting["open_times"][0]


def test_several_matches_are_listed_for_the_person_to_choose(app: App, api: FakeApi) -> None:
    with pytest.raises(ToolError, match="More than one student matches") as error:
        interviews_of(app, "Ava")

    assert "Ava Chen (Year 7, 2027, Waiting Pool, id p1)" in str(error.value)
    assert "Ava Chandra" in str(error.value)
    with pytest.raises(ToolError, match="No student matches"):
        interviews_of(app, "Zed")

    student_id = "8ff7995a-29d1-415c-8f44-3ae404d65f6d"
    api.store["applications-list/"][2]["id"] = student_id

    assert interviews_of(app, student_id)["student"]["name"] == "Ava Chandra"
    lookups = [params for _, path, params in api.requests if path == "applications-list/"]
    assert lookups[-1]["id"] == student_id


def test_booking_gives_the_student_an_interview_first(app: App, api: FakeApi) -> None:
    api.store["followups/"] += [
        automation("Interview invitation", "INTERVIEW_ASSIGNED:y1"),
        automation("Switched off", "INTERVIEW_ASSIGNED:y1", active=False),
        automation("Book your interview", "INTERVIEW_ASSIGNED:y1", delay=24),
        automation("Other type", "INTERVIEW_ASSIGNED:y2"),
        automation("Parent reminder", "PARENT_INTERVIEW_REMINDER:y1"),
    ]
    preview = book(app, "Ava Chen", "2099-03-02", "9:30", apply=False)

    assert api.writes() == []
    assert by_field(preview) == {
        "interview": (None, "Interview"),
        "booking": (None, "2099-03-02 09:30-09:55 with Kim Tan at Principal's Office"),
    }
    assert preview["student"] == AVA
    assert [row["automation"] for row in preview["automations_this_starts"]] == [
        "Interview invitation"
    ]
    assert preview["automations_this_starts"][0]["email_templates"] == ["Tour reminder"]
    assert preview["automations_not_run"]["automations"] == ["Book your interview"]
    assert "once the interview is booked" in preview["automations_not_run"]["why"]
    assert [row["automation"] for row in preview["reminder_automations"]] == ["Parent reminder"]
    assert "sends the family nothing by itself" in preview["family_told"]

    result = book(app, "Ava Chen", "2099-03-02", "09:30")

    assert result["applied"] is True
    assert api.writes() == [
        ("POST", ASSIGN, {"interview_type": "y1", "interviewer": None}),
        ("POST", "applications/p1/book_interview/", {"token": "n-p1|k2"}),
    ]
    assert interviews_of(app, "Ava Chen")["interviews"][0]["booking"]["start"] == "09:30"
    assert book(app, "Ava Chen", "2099-03-02", "09:30")["change_count"] == 0


def test_a_booked_student_is_moved_by_cancelling_first(app: App, api: FakeApi) -> None:
    api.store["followups/"].append(
        automation("Cancelled notice", "INTERVIEW_BOOKING_CANCELLED_BY_STAFF:y1")
    )
    preview = book(app, "Ben Ortiz", "2099-03-02", "09:00", apply=False)

    assert by_field(preview) == {
        "booking": (
            "2099-03-03 09:00-09:25 with Kim Tan at Principal's Office",
            "2099-03-02 09:00-09:25 with Kim Tan at Principal's Office",
        )
    }
    assert "cancelled by staff" in preview["moved"]
    assert [row["automation"] for row in preview["automations_this_starts"]] == ["Cancelled notice"]

    book(app, "Ben Ortiz", "2099-03-02", "09:00")

    assert api.writes() == [
        ("POST", "applications/p2/cancel_interview_booking/", {"booking": "b2"}),
        ("POST", "applications/p2/book_interview/", {"token": "n2|k1"}),
    ]


@pytest.mark.parametrize(
    "student, date, start, options, message",
    [
        ("Ava Chen", "2099-03-03", "09:00", {}, "No free Interview time at 09:00"),
        ("Ava Chen", "2099-03-04", "09:00", {}, "Nothing is free that day"),
        ("Ava Chen", "2099-03-02", "09:00", {"interview_type": None}, "Name the interview type"),
        ("Ava Chen", "2099-03-02", "09:00", {"interviewer": "Sam Lee"}, "No free Interview time"),
        ("Ava Chen", "2099-03-02", "09:00", {"interviewer": "Jo Park"}, "No interviewer called"),
        ("Ava Chen", "2 March", "09:00", {}, "is not a date"),
        ("Ava", "2099-03-02", "09:00", {}, "More than one student"),
        ("Ava Chen", "2001-01-01", "09:00", {}, "has already passed at the school"),
        ("Sarah Jones", "2099-03-02", "09:00", {}, "No student is called 'Sarah Jones'"),
    ],
)
def test_bookings_that_cannot_be_made_are_refused(
    app: App, api: FakeApi, student: str, date: str, start: str, options: dict, message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        book(app, student, date, start, **options)
    assert api.writes() == []


def test_a_free_time_message_lists_what_is_open(app: App) -> None:
    with pytest.raises(ToolError, match=r"Free that day: 09:30 \(Kim Tan\)"):
        book(app, "Ava Chen", "2099-03-03", "09:00")


def test_cancelling_frees_the_time_and_lists_automations(app: App, api: FakeApi) -> None:
    api.store["followups/"].append(
        automation(
            "Cancelled notice",
            "INTERVIEW_BOOKING_CANCELLED_BY_STAFF:y1",
            delay=2,
            email_templates=[],
            target_application_status=9,
            carer_sms_templates=["sms1"],
        )
    )
    preview = cancel_interview_booking(app, "ben ortiz", "interview", False)

    assert api.writes() == []
    assert by_field(preview) == {
        "booking": ("2099-03-03 09:00-09:25 with Kim Tan at Principal's Office", None)
    }
    assert preview["automations_this_starts"] == [
        {
            "automation": "Cancelled notice",
            "when": "INTERVIEW_BOOKING_CANCELLED_BY_STAFF",
            "delay_hours": 2,
            "email_templates": [],
            "set_status": "Waiting Pool",
            "sms_templates": 1,
        }
    ]

    cancel_interview_booking(app, "Ben Ortiz", None, True)

    assert api.writes() == [
        ("POST", "applications/p2/cancel_interview_booking/", {"booking": "b2"})
    ]
    with pytest.raises(ToolError, match="has no interview booked"):
        cancel_interview_booking(app, "Ben Ortiz", None, True)
    with pytest.raises(ToolError, match="has no interview booked"):
        cancel_interview_booking(app, "Ava Chen", None, True)


def test_booking_needs_the_saving_switch(locked_app: App, api: FakeApi) -> None:
    with pytest.raises(ToolError, match="Saving is switched off"):
        book(locked_app, "Ava Chen", "2099-03-02", "09:00")
    assert api.writes() == []


def test_a_lone_match_must_be_the_students_own_name(app: App, api: FakeApi) -> None:
    assert interviews_of(app, "tom")["student"]["name"] == "Tom Jones"
    with pytest.raises(ToolError, match=r"The search found Tom Jones \(.*id p4\)"):
        cancel_interview_booking(app, "Sarah Jones", None, True)
    assert api.writes() == []


def test_a_trashed_student_is_refused(app: App, api: FakeApi) -> None:
    api.store["applications-list/"][0]["application_status"] = 7

    with pytest.raises(ToolError, match="Ava Chen is in the trash"):
        book(app, "Ava Chen", "2099-03-02", "09:00")
    assert interviews_of(app, "Ava")["student"]["name"] == "Ava Chandra"
    assert api.writes() == []


def test_an_assigned_interview_only_takes_its_own_interviewer(app: App, api: FakeApi) -> None:
    api.store["interview/assigned-profiles/"][0]["interviews"][0]["interviewer"] = "i1"

    with pytest.raises(ToolError, match="assigned to Kim Tan, so only their times"):
        book(app, "Ben Ortiz", "2099-03-02", "09:00", interviewer="Sam Lee")
    assert api.writes() == []

    book(app, "Ben Ortiz", "2099-03-02", "09:00", interviewer="Kim Tan")

    assert [path for _, path, _ in api.writes()] == [
        "applications/p2/cancel_interview_booking/",
        "applications/p2/book_interview/",
    ]


def test_two_blocks_of_one_interviewer_at_the_same_time_still_book(app: App, api: FakeApi) -> None:
    api.store["interview/availabilities/"].append(availability("v4", "i1", "2099-03-02"))
    api.store["time-slots"]["v4"] = [slot("k9", "2099-03-02", "09:00")]

    book(app, "Ava Chen", "2099-03-02", "09:00", interviewer="Kim Tan")

    assert api.writes()[-1] == ("POST", "applications/p1/book_interview/", {"token": "n-p1|k1"})


def test_open_times_start_from_a_date_and_say_when_there_may_be_more(
    app: App, api: FakeApi, mocker: MockerFixture
) -> None:
    cancel_interview_booking(app, "Ben Ortiz", None, True)

    later = interviews_of(app, "Ben Ortiz", "2099-03-03")["interviews"][0]

    assert [(slot["date"], slot["start"]) for slot in later["open_times"]] == [
        ("2099-03-03", "09:00"),
        ("2099-03-03", "09:30"),
    ]
    assert "open_times_note" not in later

    mocker.patch("enrolhq_mcp.tools.bookings.SLOT_LIMIT", 2)
    first = interviews_of(app, "Ben Ortiz")["interviews"][0]

    assert [(slot["date"], slot["start"]) for slot in first["open_times"]] == [
        ("2099-03-02", "09:00"),
        ("2099-03-02", "09:30"),
    ]
    assert "from_date" in first["open_times_note"]


def test_fully_booked_blocks_do_not_use_up_the_search(
    app: App, api: FakeApi, mocker: MockerFixture
) -> None:
    cancel_interview_booking(app, "Ben Ortiz", None, True)
    for row in api.store["time-slots"]["v1"]:
        row["booking"] = "taken"
    mocker.patch("enrolhq_mcp.tools.bookings.BLOCK_LIMIT", 1)

    view = interviews_of(app, "Ben Ortiz")["interviews"][0]

    assert view["open_times"] == []
    assert "from_date" in view["open_times_note"]
