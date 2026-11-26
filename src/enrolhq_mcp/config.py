import os
from dataclasses import dataclass
from pathlib import Path

ON = {"1", "yes", "true", "on"}
ENV_FILE = "ENROLHQ_MCP_ENV_FILE"


def file_values() -> dict[str, str]:
    path = os.environ.get(ENV_FILE, "").strip()
    if not path:
        return {}
    try:
        lines = Path(path).expanduser().read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    values = {}
    for line in lines:
        key, separator, raw = line.strip().partition("=")
        if separator and not key.startswith("#"):
            values[key.strip()] = raw.strip().strip("\"'")
    return values


def value(name: str) -> str:
    return (os.environ.get(name) or file_values().get(name, "")).strip()


def flag(name: str) -> bool:
    return value(name).lower() in ON


@dataclass(frozen=True)
class Settings:
    allow_apply: bool
    data_dir: Path

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = value("ENROLHQ_MCP_DATA_DIR")
        return cls(
            allow_apply=flag("ENROLHQ_MCP_ALLOW_APPLY"),
            data_dir=Path(data_dir).expanduser() if data_dir else Path.home() / ".enrolhq-mcp",
        )
