from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


TimezoneLike = str | ZoneInfo | None


@dataclass(frozen=True, slots=True)
class UtcRange:
    """A half-open UTC interval represented in the database's ISO format."""

    start: str
    end: str


def resolve_timezone(value: TimezoneLike = None) -> ZoneInfo:
    if isinstance(value, ZoneInfo):
        return value
    name = value.strip() if isinstance(value, str) else DEFAULT_TIMEZONE_NAME
    if not name:
        raise ValueError("Timezone must not be empty")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Invalid timezone: {name!r}") from exc


def timezone_name(value: TimezoneLike = None) -> str:
    return resolve_timezone(value).key


def local_today(
    timezone: TimezoneLike = None,
    *,
    now: datetime | None = None,
) -> date:
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        raise ValueError("now must include timezone information")
    return moment.astimezone(resolve_timezone(timezone)).date()


def local_day_utc_range(value: date, timezone: TimezoneLike = None) -> UtcRange:
    return local_dates_utc_range(value, value + timedelta(days=1), timezone)


def local_dates_utc_range(
    start: date,
    end: date,
    timezone: TimezoneLike = None,
) -> UtcRange:
    """Convert local date boundaries to one half-open UTC interval.

    Each boundary is constructed as its own local midnight. This remains
    correct across daylight-saving transitions where a local day is not
    necessarily twenty-four hours long.
    """

    if end <= start:
        raise ValueError("Local date range end must be after start")
    zone = resolve_timezone(timezone)
    local_start = datetime.combine(start, time.min, tzinfo=zone)
    local_end = datetime.combine(end, time.min, tzinfo=zone)
    return UtcRange(start=_utc_iso(local_start), end=_utc_iso(local_end))


def detect_system_timezone_name() -> str:
    """Best-effort IANA timezone detection with a deterministic UTC fallback."""

    candidates: list[str] = []
    env_timezone = os.environ.get("TZ", "").strip()
    if env_timezone:
        candidates.append(_timezone_name_from_value(env_timezone))

    candidates.extend(
        value
        for value in (
            _timezone_name_from_localtime(),
            _timezone_name_from_etc_timezone(),
            _timezone_name_from_runtime(),
        )
        if value
    )
    for candidate in candidates:
        if not candidate:
            continue
        try:
            return ZoneInfo(candidate).key
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return "UTC"


def _utc_iso(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).isoformat()


def _timezone_name_from_value(value: str) -> str:
    normalized = value.removeprefix(":")
    if normalized.startswith("/"):
        try:
            return _timezone_name_from_zoneinfo_path(Path(normalized).resolve(strict=True))
        except (OSError, RuntimeError):
            return ""
    return normalized


def _timezone_name_from_localtime() -> str:
    try:
        return _timezone_name_from_zoneinfo_path(Path("/etc/localtime").resolve(strict=True))
    except (OSError, RuntimeError):
        return ""


def _timezone_name_from_zoneinfo_path(path: Path) -> str:
    parts = path.parts
    try:
        index = parts.index("zoneinfo")
    except ValueError:
        return ""
    zone_parts = list(parts[index + 1 :])
    if zone_parts and zone_parts[0] in {"posix", "right"}:
        zone_parts.pop(0)
    return "/".join(zone_parts)


def _timezone_name_from_etc_timezone() -> str:
    try:
        return Path("/etc/timezone").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _timezone_name_from_runtime() -> str:
    runtime_timezone = datetime.now().astimezone().tzinfo
    if isinstance(runtime_timezone, ZoneInfo):
        return runtime_timezone.key
    return ""


DEFAULT_TIMEZONE_NAME = detect_system_timezone_name()
