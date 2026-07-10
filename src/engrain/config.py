from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path

from .time_utils import DEFAULT_TIMEZONE_NAME, timezone_name


def default_data_home() -> Path:
    configured = os.environ.get("XDG_DATA_HOME", "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_absolute():
            return candidate
    return Path.home() / ".local" / "share"


DEFAULT_HOME = default_data_home() / "engrain"
DEFAULT_DB_PATH = DEFAULT_HOME / "engrain.sqlite3"
DEFAULT_EXPORT_DIR = DEFAULT_HOME / "exports"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_TIMEOUT_SECONDS = 600.0


@dataclass(slots=True)
class AppConfig:
    db_path: Path = DEFAULT_DB_PATH
    export_dir: Path = DEFAULT_EXPORT_DIR
    language_tool_url: str | None = None
    review_cooldown_days: int = 3
    timezone: str = DEFAULT_TIMEZONE_NAME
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
        timezone: str | None = None,
    ) -> "AppConfig":
        resolved_openai_model = openai_model or env_value("OPENAI_MODEL") or env_value("OPENAI_CHAT_MODEL")
        resolved_analyzer = analyzer or env_value("ENGRAIN_ANALYZER") or "local"
        if resolved_analyzer not in {"local", "openai"}:
            raise ValueError("ENGRAIN_ANALYZER must be local or openai")

        resolved_cooldown = env_int("ENGRAIN_REVIEW_COOLDOWN_DAYS", default=3, minimum=0)
        timezone_value = timezone if timezone is not None else env_value("ENGRAIN_TIMEZONE")
        resolved_timezone = timezone_name(timezone_value)
        resolved_timeout = (
            openai_timeout_seconds
            if openai_timeout_seconds is not None
            else DEFAULT_OPENAI_TIMEOUT_SECONDS
        )
        if not math.isfinite(resolved_timeout) or resolved_timeout <= 0:
            raise ValueError("OpenAI timeout must be a positive finite number")

        return cls(
            db_path=Path(db_path or env_value("ENGRAIN_DB") or DEFAULT_DB_PATH).expanduser(),
            export_dir=Path(export_dir or env_value("ENGRAIN_EXPORT_DIR") or DEFAULT_EXPORT_DIR).expanduser(),
            language_tool_url=language_tool_url or env_value("ENGRAIN_LANGUAGE_TOOL_URL"),
            review_cooldown_days=resolved_cooldown,
            timezone=resolved_timezone,
            analyzer=resolved_analyzer,
            openai_base_url=openai_base_url or env_value("OPENAI_BASE_URL") or DEFAULT_OPENAI_BASE_URL,
            openai_api_key=env_value("OPENAI_API_KEY"),
            openai_model=resolved_openai_model,
            openai_timeout_seconds=resolved_timeout,
        )


def env_value(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def env_int(name: str, *, default: int, minimum: int | None = None) -> int:
    raw = env_value(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value
