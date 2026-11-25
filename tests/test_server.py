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

READ_TOOLS = {"enrolhq_get_school_context", "enrolhq_get_setup", "enrolhq_get_form_guide"}


def test_every_tool_is_named_titled_and_labelled(server: MCPServer) -> None:
    tools = asyncio.run(server.list_tools())

    assert len(tools) == 13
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
        {"ENROLHQ_BASE_URL": "demo.enrolhq.test", "ENROLHQ_API_TOKEN": "token"},
        {"ENROLHQ_BASE_URL": "http://demo.enrolhq.test/api/v2/", "ENROLHQ_API_TOKEN": "token"},
        {"ENROLHQ_BASE_URL": "https://demo.enrolhq.test/", "ENROLHQ_API_TOKEN": "token"},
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
