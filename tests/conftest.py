from pathlib import Path

import pytest
from mcp.server import MCPServer
from support import FakeApi, make_client, school_store

from enrolhq_mcp.api import App
from enrolhq_mcp.config import Settings
from enrolhq_mcp.server import build_server


@pytest.fixture
def api() -> FakeApi:
    return FakeApi(school_store())


@pytest.fixture
def app(api: FakeApi, tmp_path: Path) -> App:
    return App(Settings(allow_apply=True, data_dir=tmp_path), make_client(api))


@pytest.fixture
def locked_app(api: FakeApi, tmp_path: Path) -> App:
    return App(Settings(allow_apply=False, data_dir=tmp_path), make_client(api))


@pytest.fixture
def server(app: App) -> MCPServer:
    return build_server(app)
