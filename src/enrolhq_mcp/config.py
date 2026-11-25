import os
from dataclasses import dataclass
from pathlib import Path

ON = {"1", "yes", "true", "on"}


def flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ON


@dataclass(frozen=True)
class Settings:
    allow_apply: bool
    data_dir: Path

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = os.environ.get("ENROLHQ_MCP_DATA_DIR", "").strip()
        return cls(
            allow_apply=flag("ENROLHQ_MCP_ALLOW_APPLY"),
            data_dir=Path(data_dir) if data_dir else Path.home() / ".enrolhq-mcp",
        )
