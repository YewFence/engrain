from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


DEFAULT_HOME = Path(".english-learn")
DEFAULT_DB_PATH = DEFAULT_HOME / "english-learn.sqlite3"
DEFAULT_EXPORT_DIR = Path("exports") / "english-learn"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_TIMEOUT_SECONDS = 600.0


@dataclass(slots=True)
class AppConfig:
    db_path: Path = DEFAULT_DB_PATH
    export_dir: Path = DEFAULT_EXPORT_DIR
    language_tool_url: str | None = None
    review_cooldown_days: int = 3
    analyzer: str = "local"
    openai_base_url: str = DEFAULT_OPENAI_BASE_URL
    openai_api_key: str | None = None
    openai_model: str | None = None
    openai_timeout_seconds: float = DEFAULT_OPENAI_TIMEOUT_SECONDS

    @classmethod
    def from_args(
        cls,
        db_path: str | None = None,
        export_dir: str | None = None,
        language_tool_url: str | None = None,
        analyzer: str | None = None,
        openai_base_url: str | None = None,
        openai_model: str | None = None,
        openai_timeout_seconds: float | None = None,
    ) -> "AppConfig":
        resolved_openai_model = openai_model or env_value("OPENAI_MODEL") or env_value("OPENAI_CHAT_MODEL")
        resolved_analyzer = analyzer or env_value("ENGLISH_LEARN_ANALYZER")
        if resolved_analyzer is None:
            resolved_analyzer = "openai" if resolved_openai_model else "local"

        return cls(
            db_path=Path(db_path) if db_path else DEFAULT_DB_PATH,
            export_dir=Path(export_dir) if export_dir else DEFAULT_EXPORT_DIR,
            language_tool_url=language_tool_url,
            analyzer=resolved_analyzer,
            openai_base_url=openai_base_url or env_value("OPENAI_BASE_URL") or DEFAULT_OPENAI_BASE_URL,
            openai_api_key=env_value("OPENAI_API_KEY"),
            openai_model=resolved_openai_model,
            openai_timeout_seconds=openai_timeout_seconds or DEFAULT_OPENAI_TIMEOUT_SECONDS,
        )


def env_value(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None
