from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from support import FakeApi, by_field

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.campuses import add_campus, set_campus_images

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 2000


@pytest.fixture
def logo(tmp_path: Path) -> Path:
    path = tmp_path / "logo.png"
    path.write_bytes(PNG)
    return path


def new_campus(app: App, apply: bool) -> dict:
    return add_campus(
        app,
        "North Shore",
        "7 Hill Rd",
        "Gordon",
        "NSW",
        "2072",
        None,
        "north@example.edu.au",
        None,
        apply,
    )


def test_add_campus_previews_then_creates_from_the_main_campus(app: App, api: FakeApi) -> None:
    api.store["school-campuses/"][0].update(
        slug="senior-campus",
        website="https://example.edu.au",
        from_email="no-reply@example.edu.au",
        staff_with_access=["s1", "s2"],
    )

    preview = new_campus(app, False)

    assert preview["applied"] is False
    assert api.writes() == []
    assert by_field(preview)["address"] == (None, "7 Hill Rd, Gordon, NSW, 2072")
    assert by_field(preview)["staff_with_access"] == (None, "2 staff")
    assert preview["copied_from"] == "Senior Campus"

    result = new_campus(app, True)

    assert result["applied"] is True
    [(method, path, body)] = api.writes()
    assert (method, path) == ("POST", "school-campuses/")
    assert body["name"] == "North Shore"
    assert body["slug"] == "north-shore"
    assert body["is_default"] is False
    assert body["email"] == "north@example.edu.au"
    assert body["telephone"] == "+61290000000"
    assert body["website"] == "https://example.edu.au"
    assert body["from_email"] == "no-reply@example.edu.au"
    assert body["staff_with_access"] == ["s1", "s2"]
    assert body["cms_images"] == {}
    assert body["residential_address"]["suburb"] == "Gordon"
    assert body["residential_address"]["country"] == {"alpha_2_code": "AU"}


def test_add_campus_refuses_a_name_already_in_use(app: App, api: FakeApi) -> None:
    with pytest.raises(ToolError, match="A campus called 'Junior Campus' already exists"):
        add_campus(app, "junior campus", "1 Rd", "Gordon", "NSW", "2072", None, None, None, True)
    assert api.writes() == []


def test_images_upload_to_one_campus_or_all(app: App, api: FakeApi, logo: Path) -> None:
    preview = set_campus_images(app, {"logo_dark": str(logo), "favicon": None}, None, False, False)

    assert preview["applied"] is False
    assert api.writes() == []
    assert preview["campuses"] == ["Senior Campus"]
    assert by_field(preview) == {"Senior Campus: logo_dark": ("an image", "logo.png (2 KB)")}
    assert preview["recommended"]["logo_dark"].startswith("Logo (600x400")

    result = set_campus_images(app, {"logo_dark": str(logo)}, None, True, True)

    assert result["campuses"] == ["Senior Campus", "Junior Campus"]
    writes = api.writes()
    assert [(method, path) for method, path, _ in writes] == [
        ("PUT", "school-campuses/c1/"),
        ("PUT", "school-campuses/c2/"),
    ]
    for _, _, body in writes:
        assert list(body["cms_images"]) == ["logo_dark"]
        assert body["cms_images"]["logo_dark"].startswith("data:image/png;base64,")


def test_images_refuse_bad_slots_and_files(
    app: App, api: FakeApi, tmp_path: Path, logo: Path
) -> None:
    text_file = tmp_path / "notes.png"
    text_file.write_text("not an image")

    with pytest.raises(ToolError, match="Unknown image slot 'logo'. Slots: "):
        set_campus_images(app, {"logo": str(logo)}, None, False, True)
    with pytest.raises(ToolError, match="favicon: no file at "):
        set_campus_images(app, {"favicon": str(tmp_path / "gone.png")}, None, False, True)
    with pytest.raises(ToolError, match="favicon: notes.png is not a PNG, JPEG"):
        set_campus_images(app, {"favicon": str(text_file)}, None, False, True)
    with pytest.raises(ToolError, match="Name one campus or set all_campuses"):
        set_campus_images(app, {"favicon": str(logo)}, "Junior Campus", True, True)
    assert api.writes() == []
