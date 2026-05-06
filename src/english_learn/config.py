from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


DEFAULT_HOME = Path(".english-learn")
DEFAULT_DB_PATH = DEFAULT_HOME / "english-learn.sqlite3"
DEFAULT_EXPORT_DIR = Path("exports") / "english-learn"


@dataclass(slots=True)
class AppConfig:
    db_path: Path = DEFAULT_DB_PATH
    export_dir: Path = DEFAULT_EXPORT_DIR
    language_tool_url: str | None = None
    review_cooldown_days: int = 3

    @classmethod
    def from_args(
        cls,
        db_path: str | None = None,
        export_dir: str | None = None,
        language_tool_url: str | None = None,
    ) -> "AppConfig":
        return cls(
            db_path=Path(db_path) if db_path else DEFAULT_DB_PATH,
            export_dir=Path(export_dir) if export_dir else DEFAULT_EXPORT_DIR,
            language_tool_url=language_tool_url,
        )
