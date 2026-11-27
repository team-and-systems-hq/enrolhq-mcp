import asyncio
import importlib.util
import json
import re
import tomllib
import zipfile
from pathlib import Path
from types import ModuleType

import pytest
from mcp.server import MCPServer
from pytest_mock import MockerFixture

ROOT = Path(__file__).resolve().parents[1]
SDK_REF = "a" * 40
WHEEL = "enrolhq-9.9.9-py3-none-any.whl"
EXPORTED = "# exported\nmcp==2.3.0\nanyio==4.9.0 ; python_full_version >= '3.11'\nenrolhq @ git+x\n"


@pytest.fixture
def builder(mocker: MockerFixture) -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_mcpb", ROOT / "scripts" / "build_mcpb.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def sdk_wheel(sdk_ref: str, vendor: Path) -> Path:
        vendor.mkdir()
        (vendor / WHEEL).write_bytes(sdk_ref.encode())
        return vendor / WHEEL

    def run(*command: str) -> str:
        if command[1] == "lock":
            (Path(command[-1]) / "uv.lock").write_text("locked")
        return EXPORTED

    mocker.patch.object(module, "sdk_wheel", side_effect=sdk_wheel)
    module.commands = mocker.patch.object(module, "run", side_effect=run)
    return module


def test_the_extension_holds_the_server_and_what_it_needs(
    builder: ModuleType, tmp_path: Path
) -> None:
    (tmp_path / "enrolhq-setup").mkdir()
    (tmp_path / "enrolhq-setup" / "notes.txt").write_text("keep me")

    output = builder.build(tmp_path, sdk_ref=SDK_REF)

    with zipfile.ZipFile(output) as archive:
        names = set(archive.namelist())
        project = tomllib.loads(archive.read("pyproject.toml").decode())
        wheel = archive.read(f"vendor/{WHEEL}")
    sources = {
        f"src/enrolhq_mcp/{path.relative_to(ROOT / 'src' / 'enrolhq_mcp').as_posix()}"
        for path in (ROOT / "src" / "enrolhq_mcp").rglob("*.py")
    }
    assert output.name == f"enrolhq-setup-{project['project']['version']}.mcpb"
    assert names == {
        "manifest.json",
        "pyproject.toml",
        "uv.lock",
        "icon.png",
        "src/server.py",
        f"vendor/{WHEEL}",
        *sources,
    }
    assert wheel == SDK_REF.encode()
    assert "build-system" not in project
    assert project["project"]["dependencies"] == [
        "mcp>=2,<3",
        "enrolhq",
        "tzdata; sys_platform == 'win32'",
        "fonttools>=4.69.1",
        "brotli>=1.2.1",
    ]
    assert project["tool"]["uv"]["sources"] == {"enrolhq": {"path": f"vendor/{WHEEL}"}}
    assert project["tool"]["uv"]["constraint-dependencies"] == [
        "mcp==2.3.0",
        "anyio==4.9.0 ; python_full_version >= '3.11'",
    ]
    assert (tmp_path / "enrolhq-setup" / "notes.txt").read_text() == "keep me"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["enrolhq-setup", output.name]


def test_the_lock_is_made_after_the_files_are_in_place(builder: ModuleType, tmp_path: Path) -> None:
    builder.build(tmp_path, sdk_ref=SDK_REF)

    export, lock = [call.args for call in builder.commands.call_args_list]
    assert export[:2] == ("uv", "export")
    assert {"--frozen", "--no-dev", "--no-emit-project"} <= set(export)
    assert lock[:3] == ("uv", "lock", "--directory")
    assert Path(lock[3]).name == "enrolhq-setup"


def test_the_manifest_matches_the_server(
    builder: ModuleType, tmp_path: Path, server: MCPServer
) -> None:
    output = builder.build(tmp_path, sdk_ref=SDK_REF)

    with zipfile.ZipFile(output) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        project = tomllib.loads(archive.read("pyproject.toml").decode())["project"]
    tools = asyncio.run(server.list_tools())
    launch = manifest["server"]["mcp_config"]
    asked = set(re.findall(r"\$\{user_config\.(\w+)\}", json.dumps(launch)))
    assert manifest["version"] == project["version"]
    assert sorted(tool["name"] for tool in manifest["tools"]) == sorted(tool.name for tool in tools)
    assert all(tool["description"].endswith(".") for tool in manifest["tools"])
    assert manifest["server"]["type"] == "uv"
    assert launch["args"][-1] == manifest["server"]["entry_point"] == "src/server.py"
    assert asked == set(manifest["user_config"])
    assert manifest["user_config"]["api_token"]["sensitive"] is True
    assert manifest["user_config"]["allow_saving"]["default"] is False


def test_the_sdk_commit_comes_from_the_lock_file(builder: ModuleType) -> None:
    assert re.fullmatch(r"[0-9a-f]{40}", builder.locked_sdk_ref())
