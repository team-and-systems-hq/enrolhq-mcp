import asyncio
import importlib.util
import json
import re
import tomllib
import zipfile
from pathlib import Path
from types import ModuleType

from mcp.server import MCPServer

ROOT = Path(__file__).resolve().parents[1]
SDK_REF = "a" * 40


def builder() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_mcpb", ROOT / "scripts" / "build_mcpb.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_extension_holds_the_server_and_nothing_else(tmp_path: Path) -> None:
    output = builder().build(tmp_path, sdk_ref=SDK_REF, lock=False)

    with zipfile.ZipFile(output) as archive:
        names = set(archive.namelist())
        project = tomllib.loads(archive.read("pyproject.toml").decode())
    sources = {
        f"src/enrolhq_mcp/{path.relative_to(ROOT / 'src' / 'enrolhq_mcp').as_posix()}"
        for path in (ROOT / "src" / "enrolhq_mcp").rglob("*.py")
    }
    assert output.name == f"enrolhq-setup-{project['project']['version']}.mcpb"
    assert names == {"manifest.json", "pyproject.toml", "icon.png", "src/server.py", *sources}
    assert "build-system" not in project
    assert project["project"]["dependencies"] == [
        "mcp>=2,<3",
        f"enrolhq @ https://github.com/team-and-systems-hq/enrolhq-python/archive/{SDK_REF}.zip",
    ]


def test_the_manifest_matches_the_server(tmp_path: Path, server: MCPServer) -> None:
    output = builder().build(tmp_path, sdk_ref=SDK_REF, lock=False)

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


def test_the_sdk_commit_comes_from_the_lock_file() -> None:
    assert re.fullmatch(r"[0-9a-f]{40}", builder().locked_sdk_ref())
