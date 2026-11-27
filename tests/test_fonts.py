import base64
import io
from pathlib import Path

import pytest
from fontTools.ttLib import TTFont
from mcp.server.mcpserver.exceptions import ToolError
from support import FakeApi, by_field, tiny_font

from enrolhq_mcp.api import App
from enrolhq_mcp.tools.fonts import converted, upload_font


def decoded(uri: str) -> bytes:
    return base64.b64decode(uri.partition("base64,")[2])


@pytest.fixture
def ttf(tmp_path: Path) -> str:
    path = tmp_path / "Brand-Bold.ttf"
    path.write_bytes(tiny_font())
    return str(path)


def test_a_ttf_is_uploaded_as_woff_and_woff2(app: App, api: FakeApi, ttf: str) -> None:
    preview = upload_font(app, " Brand Bold ", [ttf], None, False)

    assert api.writes() == []
    assert by_field(preview) == {"font_library": (None, "Brand Bold")}
    assert preview["files"] == {
        "woff": "made from Brand-Bold.ttf, 1 KB",
        "woff2": "made from Brand-Bold.ttf, 1 KB",
    }
    assert "cannot be removed" in preview["permanent"]

    upload_font(app, "Brand Bold", [ttf], None, True)

    ((method, path, body),) = api.writes()
    assert (method, path, body["name"]) == ("POST", "cms-fonts/", "Brand Bold")
    assert decoded(body["woff"])[:4] == b"wOFF"
    assert decoded(body["woff2"])[:4] == b"wOF2"
    assert TTFont(io.BytesIO(decoded(body["woff2"]))).getGlyphOrder() == [".notdef", "A"]


def test_the_font_can_go_straight_into_slots(app: App, api: FakeApi, ttf: str) -> None:
    result = upload_font(app, "Brand Bold", [ttf], ["bold", "regular", "bold"], True)

    assert by_field(result) == {
        "font_library": (None, "Brand Bold"),
        "fonts.bold": (None, "Brand Bold"),
        "fonts.regular": ("DINOT Regular", "Brand Bold"),
    }
    upload, assign = api.writes()
    assert upload[1] == "cms-fonts/"
    assert assign[:2] == ("PUT", "cms-look-and-feel/")
    assert assign[2]["fonts"] == {
        "light": None,
        "regular": "new-1",
        "medium": None,
        "bold": "new-1",
        "brand": None,
    }
    assert assign[2]["palette"] == {"primary_color": "#112233", "secondary_color": "#445566"}


def test_a_given_woff_pair_is_sent_as_it_is(app: App, api: FakeApi, tmp_path: Path) -> None:
    woff = converted("x", tiny_font(), "woff")
    woff2 = converted("x", tiny_font(), "woff2")
    (tmp_path / "a.woff2").write_bytes(woff2)
    (tmp_path / "a.woff").write_bytes(woff)

    result = upload_font(
        app, "Brand", [str(tmp_path / "a.woff2"), str(tmp_path / "a.woff")], None, True
    )

    assert result["files"] == {"woff": "a.woff, 1 KB", "woff2": "a.woff2, 1 KB"}
    body = api.writes()[0][2]
    assert (decoded(body["woff"]), decoded(body["woff2"])) == (woff, woff2)


def test_one_web_font_file_is_converted_to_the_other(
    app: App, api: FakeApi, tmp_path: Path
) -> None:
    (tmp_path / "a.woff2").write_bytes(converted("x", tiny_font(), "woff2"))

    result = upload_font(app, "Brand", [str(tmp_path / "a.woff2")], None, True)

    assert result["files"]["woff"] == "made from a.woff2, 1 KB"
    assert decoded(api.writes()[0][2]["woff"])[:4] == b"wOFF"


def test_uploads_that_cannot_be_made_are_refused(
    app: App, api: FakeApi, ttf: str, tmp_path: Path
) -> None:
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    (tmp_path / "broken.ttf").write_bytes(b"\x00\x01\x00\x00" + b"\x00" * 40)
    cases = [
        ("DINOT regular", [ttf], None, "already in the library"),
        ("", [ttf], None, "1 to 50 characters"),
        ("Brand", [ttf], ["heading"], "No font slot"),
        ("Brand", [], None, "one font file"),
        ("Brand", [ttf, ttf], None, "WOFF and the WOFF2"),
        ("Brand", [str(tmp_path / "missing.ttf")], None, "No file at"),
        ("Brand", [str(tmp_path / "logo.png")], None, "is not a TTF, OTF, WOFF or WOFF2"),
        ("Brand", [str(tmp_path / "broken.ttf")], None, "could not be read as a font"),
    ]
    for name, files, slots, message in cases:
        with pytest.raises(ToolError, match=message):
            upload_font(app, name, files, slots, True)
    assert api.writes() == []


def test_a_pair_must_be_one_font_and_both_must_parse(
    app: App, api: FakeApi, tmp_path: Path
) -> None:
    other = TTFont(io.BytesIO(tiny_font()))
    other["name"].setName("Bold", 2, 3, 1, 0x409)
    other["name"].setName("Bold", 2, 1, 0, 0)
    bold = io.BytesIO()
    other.save(bold)
    (tmp_path / "regular.woff").write_bytes(converted("x", tiny_font(), "woff"))
    (tmp_path / "bold.woff2").write_bytes(converted("x", bold.getvalue(), "woff2"))
    (tmp_path / "cut.woff2").write_bytes(converted("x", tiny_font(), "woff2")[:60])
    regular = str(tmp_path / "regular.woff")

    with pytest.raises(ToolError, match="are not the same font: one is Check Regular"):
        upload_font(app, "Brand", [regular, str(tmp_path / "bold.woff2")], None, True)
    with pytest.raises(ToolError, match="cut.woff2 could not be read as a font"):
        upload_font(app, "Brand", [regular, str(tmp_path / "cut.woff2")], None, True)
    assert api.writes() == []


def test_a_file_that_is_too_big_is_refused_before_it_is_read(
    app: App, api: FakeApi, tmp_path: Path
) -> None:
    big = tmp_path / "big.ttf"
    with big.open("wb") as handle:
        handle.truncate(5_000_001)

    with pytest.raises(ToolError, match="big.ttf is 5000 KB"):
        upload_font(app, "Brand", [str(big)], None, True)
    assert api.writes() == []


def test_uploading_needs_the_saving_switch(locked_app: App, api: FakeApi, ttf: str) -> None:
    with pytest.raises(ToolError, match="Saving is switched off"):
        upload_font(locked_app, "Brand Bold", [ttf], None, True)
    assert api.writes() == []
