import asyncio
import re
from pathlib import Path

import pytest
from mcp.server import MCPServer
from pytest_mock import MockerFixture
from support import FakeApi, call

from enrolhq_mcp.api import App
from enrolhq_mcp.config import Settings
from enrolhq_mcp.server import build_server

READ_TOOLS = {
    "enrolhq_get_school_context",
    "enrolhq_get_setup",
    "enrolhq_get_form_guide",
    "enrolhq_get_student_interviews",
}


def test_every_tool_is_named_titled_and_labelled(server: MCPServer) -> None:
    tools = asyncio.run(server.list_tools())

    assert len(tools) == 33
    for tool in tools:
        assert re.fullmatch(r"enrolhq_[a-z_]{1,56}", tool.name)
        assert tool.title
        assert len(tool.description) > 80
        assert tool.annotations.title == tool.title
        assert tool.annotations.read_only_hint is (tool.name in READ_TOOLS)
        assert tool.annotations.destructive_hint is (tool.name not in READ_TOOLS)
        assert tool.annotations.open_world_hint is False


def test_every_change_tool_previews_by_default(server: MCPServer) -> None:
    tools = asyncio.run(server.list_tools())

    for tool in tools:
        if tool.name in READ_TOOLS:
            continue
        assert tool.input_schema["properties"]["apply"]["default"] is False


def test_a_tool_call_returns_the_preview(server: MCPServer, api: FakeApi) -> None:
    result = call(server, "enrolhq_update_branding", {"primary_color": "#0B2341"})

    assert result.is_error is False
    assert result.structured_content["applied"] is False
    assert result.structured_content["changes"] == [
        {"field": "primary_color", "from": "#112233", "to": "#0B2341"}
    ]
    assert api.writes() == []


def test_a_bad_value_comes_back_as_a_readable_error(server: MCPServer) -> None:
    result = call(server, "enrolhq_update_branding", {"primary_color": "navy"})

    assert result.is_error is True
    assert "primary_color must look like #0B2341" in result.content[0].text


def test_an_api_error_is_explained(server: MCPServer) -> None:
    result = call(server, "enrolhq_get_setup", {"area": "form", "form": "Missing form"})

    assert result.is_error is True
    assert "No form called 'Missing form'. Forms: Enquiry, Media Consent." in result.content[0].text


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {"ENROLHQ_BASE_URL": "https://demo.enrolhq.test/api/v2/"},
        {"ENROLHQ_API_TOKEN": "token"},
        {"ENROLHQ_BASE_URL": "http://demo.enrolhq.test/api/v2/", "ENROLHQ_API_TOKEN": "token"},
        {"ENROLHQ_BASE_URL": "http://demo.enrolhq.test", "ENROLHQ_API_TOKEN": "token"},
        {"ENROLHQ_BASE_URL": "${user_config.school_address}", "ENROLHQ_API_TOKEN": "token"},
        {"ENROLHQ_BASE_URL": "https:/demo.enrolhq.test", "ENROLHQ_API_TOKEN": "token"},
        {"ENROLHQ_BASE_URL": "newschool", "ENROLHQ_API_TOKEN": "token"},
    ],
)
def test_a_missing_connection_is_explained(
    environment: dict[str, str], tmp_path: Path, mocker: MockerFixture
) -> None:
    mocker.patch.dict("os.environ", environment, clear=True)
    client = mocker.patch("enrolhq_mcp.api.EnrolHQClient")
    server = build_server(App(Settings(allow_apply=False, data_dir=tmp_path)))

    result = call(server, "enrolhq_get_school_context", {})

    assert result.is_error is True
    assert "EnrolHQ is not connected" in result.content[0].text
    client.assert_not_called()


@pytest.mark.parametrize(
    ("given", "address"),
    [
        ("https://demo.enrolhq.test/api/v2/", "https://demo.enrolhq.test/api/v2/"),
        ("https://demo.enrolhq.test", "https://demo.enrolhq.test/api/v2/"),
        ("demo.enrolhq.test", "https://demo.enrolhq.test/api/v2/"),
        (" https://demo.enrolhq.test/dashboard/contacts/ ", "https://demo.enrolhq.test/api/v2/"),
        ("http://localhost:8000", "http://localhost:8000/api/v2/"),
        ("localhost:8000", "http://localhost:8000/api/v2/"),
        ("https://demo.enrolhq.test/api/", "https://demo.enrolhq.test/api/v2/"),
        ("https://demo.enrolhq.test/api/v2/students/?a=1", "https://demo.enrolhq.test/api/v2/"),
        ("https://demo.enrolhq.test/api/v3alpha/", "https://demo.enrolhq.test/api/v3alpha/"),
    ],
)
def test_a_plain_school_address_becomes_the_api_address(
    given: str, address: str, tmp_path: Path, mocker: MockerFixture
) -> None:
    environment = {"ENROLHQ_BASE_URL": given, "ENROLHQ_API_TOKEN": "token"}
    mocker.patch.dict("os.environ", environment, clear=True)
    client = mocker.patch("enrolhq_mcp.api.EnrolHQClient")

    assert App(Settings(allow_apply=False, data_dir=tmp_path)).client is client.return_value
    client.assert_called_once_with(base_url=address, api_token="token")


def test_the_connection_comes_only_from_the_servers_own_settings(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    environment = {
        "ENROLHQ_BASE_URL": "https://demo.enrolhq.test/api/v2/",
        "ENROLHQ_API_TOKEN": "token",
    }
    mocker.patch.dict("os.environ", environment, clear=True)
    client = mocker.patch("enrolhq_mcp.api.EnrolHQClient")

    assert App(Settings(allow_apply=False, data_dir=tmp_path)).client is client.return_value
    client.assert_called_once_with(base_url="https://demo.enrolhq.test/api/v2/", api_token="token")


def test_settings_can_come_from_a_named_file(tmp_path: Path, mocker: MockerFixture) -> None:
    env_file = tmp_path / "school.env"
    env_file.write_text(
        "# one school\n"
        "ENROLHQ_BASE_URL=https://demo.enrolhq.test/api/v2/\n"
        'ENROLHQ_API_TOKEN="from-file"\n'
        "ENROLHQ_MCP_ALLOW_APPLY=yes\n"
    )
    mocker.patch.dict("os.environ", {"ENROLHQ_MCP_ENV_FILE": str(env_file)}, clear=True)
    client = mocker.patch("enrolhq_mcp.api.EnrolHQClient")

    settings = Settings.from_env()

    assert settings.allow_apply is True
    assert App(settings).client is client.return_value
    client.assert_called_once_with(
        base_url="https://demo.enrolhq.test/api/v2/", api_token="from-file"
    )


def test_the_servers_own_settings_win_over_the_file(tmp_path: Path, mocker: MockerFixture) -> None:
    env_file = tmp_path / "school.env"
    env_file.write_text("ENROLHQ_API_TOKEN=from-file\nENROLHQ_MCP_ALLOW_APPLY=yes\n")
    environment = {
        "ENROLHQ_MCP_ENV_FILE": str(env_file),
        "ENROLHQ_BASE_URL": "https://demo.enrolhq.test/api/v2/",
        "ENROLHQ_API_TOKEN": "from-settings",
        "ENROLHQ_MCP_ALLOW_APPLY": "no",
    }
    mocker.patch.dict("os.environ", environment, clear=True)
    client = mocker.patch("enrolhq_mcp.api.EnrolHQClient")

    settings = Settings.from_env()

    assert settings.allow_apply is False
    assert App(settings).client is client.return_value
    client.assert_called_once_with(
        base_url="https://demo.enrolhq.test/api/v2/", api_token="from-settings"
    )


def test_a_file_that_is_not_named_is_never_read(tmp_path: Path, mocker: MockerFixture) -> None:
    (tmp_path / ".env").write_text(
        "ENROLHQ_BASE_URL=https://other.enrolhq.test/api/v2/\nENROLHQ_API_TOKEN=stray\n"
    )
    mocker.patch.dict("os.environ", {}, clear=True)
    mocker.patch("os.getcwd", return_value=str(tmp_path))
    client = mocker.patch("enrolhq_mcp.api.EnrolHQClient")
    server = build_server(App(Settings.from_env()))

    result = call(server, "enrolhq_get_school_context", {})

    assert result.is_error is True
    assert "EnrolHQ is not connected" in result.content[0].text
    client.assert_not_called()


def test_a_missing_named_file_is_explained(tmp_path: Path, mocker: MockerFixture) -> None:
    mocker.patch.dict(
        "os.environ", {"ENROLHQ_MCP_ENV_FILE": str(tmp_path / "gone.env")}, clear=True
    )
    server = build_server(App(Settings.from_env()))

    result = call(server, "enrolhq_get_school_context", {})

    assert result.is_error is True
    assert "the file named by ENROLHQ_MCP_ENV_FILE" in result.content[0].text
