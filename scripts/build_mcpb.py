import argparse
import importlib.util
import io
import json
import re
import shutil
import subprocess
import tempfile
import tomllib
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "enrolhq_mcp"
SDK_ARCHIVE = "https://github.com/team-and-systems-hq/enrolhq-python/archive/{ref}.zip"
SDK_LOCKED = re.compile(r"enrolhq-python\?branch=main#([0-9a-f]{40})")
PINNED = re.compile(r"^[A-Za-z0-9._-]+==\S+")


def run(*command: str) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def locked_sdk_ref() -> str:
    match = SDK_LOCKED.search((ROOT / "uv.lock").read_text(encoding="utf-8"))
    if match is None:
        raise SystemExit("uv.lock names no enrolhq-python commit. Pass --sdk-ref.")
    return match.group(1)


def tool_texts() -> dict[str, Any]:
    spec = importlib.util.spec_from_file_location("enrolhq_mcp_texts", PACKAGE / "texts.py")
    if spec is None or spec.loader is None:
        raise SystemExit("Could not read the tool texts.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.TOOLS


def first_sentence(text: str) -> str:
    return text.split(". ")[0].rstrip(".") + "."


def sdk_wheel(sdk_ref: str, vendor: Path) -> Path:
    with tempfile.TemporaryDirectory() as scratch:
        with urllib.request.urlopen(SDK_ARCHIVE.format(ref=sdk_ref)) as response:
            zipfile.ZipFile(io.BytesIO(response.read())).extractall(scratch)
        (source,) = Path(scratch).iterdir()
        run("uv", "build", "--wheel", str(source), "--out-dir", str(vendor))
    (wheel,) = vendor.glob("enrolhq-*.whl")
    for other in vendor.iterdir():
        if other != wheel:
            other.unlink()
    return wheel


def tested_versions() -> list[str]:
    exported = run(
        "uv",
        "export",
        "--directory",
        str(ROOT),
        "--frozen",
        "--no-dev",
        "--no-emit-project",
        "--no-hashes",
    )
    return [line.strip() for line in exported.splitlines() if PINNED.match(line)]


def bundle_pyproject(project: dict[str, Any], wheel: str, constraints: list[str]) -> str:
    return "\n".join(
        [
            "[project]",
            f"name = {json.dumps(project['name'])}",
            f"version = {json.dumps(project['version'])}",
            f"description = {json.dumps(project['description'])}",
            f"requires-python = {json.dumps(project['requires-python'])}",
            "dependencies = [",
            *[f"    {json.dumps(dependency)}," for dependency in project["dependencies"]],
            "]",
            "",
            "[tool.uv]",
            "constraint-dependencies = [",
            *[f"    {json.dumps(constraint)}," for constraint in constraints],
            "]",
            "",
            "[tool.uv.sources]",
            f"enrolhq = {{ path = {json.dumps(wheel)} }}",
            "",
        ]
    )


def stage(directory: Path, sdk_ref: str) -> dict[str, Any]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    manifest = json.loads((ROOT / "mcpb" / "manifest.json").read_text(encoding="utf-8"))
    manifest["version"] = project["version"]
    manifest["tools"] = [
        {"name": name, "description": first_sentence(text.description)}
        for name, text in tool_texts().items()
    ]
    wheel = sdk_wheel(sdk_ref, directory / "vendor")
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", "utf-8")
    (directory / "pyproject.toml").write_text(
        bundle_pyproject(project, f"vendor/{wheel.name}", tested_versions()), "utf-8"
    )
    shutil.copy(ROOT / "mcpb" / "icon.png", directory / "icon.png")
    for source in sorted(PACKAGE.rglob("*.py")):
        target = directory / "src" / "enrolhq_mcp" / source.relative_to(PACKAGE)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, target)
    shutil.copy(ROOT / "mcpb" / "server.py", directory / "src" / "server.py")
    run("uv", "lock", "--directory", str(directory))
    return manifest


def pack(directory: Path, output: Path) -> None:
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(directory).as_posix())


def build(output_dir: Path, sdk_ref: str | None = None) -> Path:
    with tempfile.TemporaryDirectory() as scratch:
        staging = Path(scratch) / "enrolhq-setup"
        staging.mkdir()
        manifest = stage(staging, sdk_ref or locked_sdk_ref())
        output_dir.mkdir(parents=True, exist_ok=True)
        output = output_dir / f"{manifest['name']}-{manifest['version']}.mcpb"
        pack(staging, output)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the EnrolHQ Setup desktop extension.")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--sdk-ref", help="An enrolhq-python commit. Default: the one in uv.lock.")
    arguments = parser.parse_args()
    print(build(arguments.output_dir, arguments.sdk_ref))


if __name__ == "__main__":
    main()
