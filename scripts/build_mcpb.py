import argparse
import json
import re
import shutil
import subprocess
import tomllib
import zipfile
from pathlib import Path
from typing import Any

from enrolhq_mcp.texts import TOOLS

ROOT = Path(__file__).resolve().parents[1]
SDK_ARCHIVE = "https://github.com/team-and-systems-hq/enrolhq-python/archive/{ref}.zip"
SDK_LOCKED = re.compile(r"enrolhq-python\?branch=main#([0-9a-f]{40})")


def locked_sdk_ref() -> str:
    match = SDK_LOCKED.search((ROOT / "uv.lock").read_text(encoding="utf-8"))
    if match is None:
        raise SystemExit("uv.lock names no enrolhq-python commit. Pass --sdk-ref.")
    return match.group(1)


def first_sentence(text: str) -> str:
    return text.split(". ")[0].rstrip(".") + "."


def bundle_pyproject(project: dict[str, Any], sdk_ref: str) -> str:
    sdk = f"enrolhq @ {SDK_ARCHIVE.format(ref=sdk_ref)}"
    dependencies = [sdk if name == "enrolhq" else name for name in project["dependencies"]]
    return "\n".join(
        [
            "[project]",
            f"name = {json.dumps(project['name'])}",
            f"version = {json.dumps(project['version'])}",
            f"description = {json.dumps(project['description'])}",
            f"requires-python = {json.dumps(project['requires-python'])}",
            "dependencies = [",
            *[f"    {json.dumps(dependency)}," for dependency in dependencies],
            "]",
            "",
        ]
    )


def stage(directory: Path, sdk_ref: str) -> dict[str, Any]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    manifest = json.loads((ROOT / "mcpb" / "manifest.json").read_text(encoding="utf-8"))
    manifest["version"] = project["version"]
    manifest["tools"] = [
        {"name": name, "description": first_sentence(text.description)}
        for name, text in TOOLS.items()
    ]
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", "utf-8")
    (directory / "pyproject.toml").write_text(bundle_pyproject(project, sdk_ref), "utf-8")
    shutil.copy(ROOT / "mcpb" / "icon.png", directory / "icon.png")
    shutil.copytree(
        ROOT / "src" / "enrolhq_mcp",
        directory / "src" / "enrolhq_mcp",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copy(ROOT / "mcpb" / "server.py", directory / "src" / "server.py")
    return manifest


def pack(directory: Path, output: Path) -> None:
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(directory).as_posix())


def build(output_dir: Path, sdk_ref: str | None = None, lock: bool = True) -> Path:
    staging = output_dir / "enrolhq-setup"
    manifest = stage(staging, sdk_ref or locked_sdk_ref())
    if lock:
        subprocess.run(["uv", "lock", "--directory", str(staging)], check=True)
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
