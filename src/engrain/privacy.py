from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

PUBLIC_SOURCE_FINGERPRINT_LENGTH = 16
LOCAL_PATH_PLACEHOLDER = "<LOCAL_PATH>"

_PROVIDER_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}")
_PUBLIC_SOURCE_RE = re.compile(
    rf"(?P<provider>[a-z0-9][a-z0-9._-]{{0,31}})#(?P<fingerprint>[0-9a-f]{{{PUBLIC_SOURCE_FINGERPRINT_LENGTH}}})"
)
_QUOTED_UNIX_PATH_RE = re.compile(
    r"(?P<quote>['\"])(?P<path>(?:~/|/(?!/)).*?)(?P=quote)"
)
_UNIX_PATH_RE = re.compile(
    r"(?<![\w/])(?:~/|/(?!/))(?:[^/\s,;:<>\"'`|)\]}]+/)+[^/\s,;:<>\"'`|)\]}]+"
)
_QUOTED_WINDOWS_PATH_RE = re.compile(r"(?P<quote>['\"])(?P<path>[A-Za-z]:\\.*?)(?P=quote)")
_WINDOWS_PATH_RE = re.compile(r"\b[A-Za-z]:(?:\\|/)[^\s,;<>\"'`|)\]}]+")
_UNC_PATH_RE = re.compile(r"(?<!\\)\\\\[^\s\\]+\\[^\s,;<>\"'`|)\]}]+")
_FILE_URI_RE = re.compile(r"\bfile:///(?!/)[^\s,;<>\"'`|)\]}]+")
_LEGACY_SOURCE_SUMMARY_RE = re.compile(
    r"(?P<summary>[A-Za-z0-9][A-Za-z0-9._-]{0,31}:[^\s:@]+:[^\s@]+@(?:sqlite:)?"
    r"(?:~/|/(?!/)|[A-Za-z]:(?:\\|/)|\\\\)"
    r"[^\s,;:<>\"'`|)\]}]*)"
)
_SOURCE_KEYS = frozenset({"source", "source_ref", "source_reference", "source_summary"})


def public_source_summary(
    source_type: object,
    session_id: object = "",
    source_id: object = "",
    source_path: object = "",
) -> str:
    """Return a stable public source reference without exposing local identifiers."""

    raw_source_type = _string_value(source_type)
    provider = _public_provider(raw_source_type)
    raw_session_id = _string_value(session_id)
    raw_source_id = _string_value(source_id)
    identity_parts = [raw_source_type, raw_session_id, raw_source_id]
    if not raw_session_id and not raw_source_id:
        identity_parts.append(_string_value(source_path))
    identity = "\x1f".join(identity_parts)
    fingerprint = hashlib.sha256(f"engrain-public-source-v1\x1f{identity}".encode("utf-8")).hexdigest()
    return f"{provider}#{fingerprint[:PUBLIC_SOURCE_FINGERPRINT_LENGTH]}"


def public_source_summary_for_input(input_row: Any) -> str:
    return public_source_summary(
        _field(input_row, "source_type"),
        _field(input_row, "session_id"),
        _field(input_row, "source_id"),
        _field(input_row, "source_path"),
    )


def public_source_summary_from_stored(value: object) -> str:
    """Normalize both current and legacy stored source summaries."""

    raw = _string_value(value).strip()
    if _PUBLIC_SOURCE_RE.fullmatch(raw):
        return raw

    identity, separator, source_path = raw.partition("@")
    parts = identity.split(":", 2)
    if len(parts) == 3:
        source_type, session_id, source_id = parts
    elif len(parts) == 2:
        source_type, source_id = parts
        session_id = ""
    else:
        source_type = parts[0] if parts else ""
        session_id = ""
        source_id = identity
    return public_source_summary(source_type, session_id, source_id, source_path if separator else "")


def sanitize_public_text(text: str) -> str:
    """Normalize legacy source references and remove remaining local paths."""

    text = _LEGACY_SOURCE_SUMMARY_RE.sub(
        lambda match: public_source_summary_from_stored(match.group("summary")),
        text,
    )
    return redact_local_paths(text)


def redact_local_paths(text: str) -> str:
    """Remove absolute local filesystem paths from text crossing a public boundary."""

    def replace_quoted(match: re.Match[str]) -> str:
        quote = match.group("quote")
        return f"{quote}{LOCAL_PATH_PLACEHOLDER}{quote}"

    text = _QUOTED_UNIX_PATH_RE.sub(replace_quoted, text)
    text = _QUOTED_WINDOWS_PATH_RE.sub(replace_quoted, text)
    text = _FILE_URI_RE.sub(LOCAL_PATH_PLACEHOLDER, text)
    text = _UNC_PATH_RE.sub(LOCAL_PATH_PLACEHOLDER, text)
    text = _WINDOWS_PATH_RE.sub(LOCAL_PATH_PLACEHOLDER, text)
    return _UNIX_PATH_RE.sub(LOCAL_PATH_PLACEHOLDER, text)


def sanitize_outbound_payload(value: Any, *, field_name: str | None = None) -> Any:
    """Recursively enforce the no-local-path rule for network payloads."""

    if isinstance(value, str):
        if field_name and field_name.casefold() in _SOURCE_KEYS:
            return public_source_summary_from_stored(value)
        return sanitize_public_text(value)
    if isinstance(value, Mapping):
        return {key: sanitize_outbound_payload(item, field_name=str(key)) for key, item in value.items()}
    if isinstance(value, list):
        return [sanitize_outbound_payload(item, field_name=field_name) for item in value]
    if isinstance(value, tuple):
        return tuple(sanitize_outbound_payload(item, field_name=field_name) for item in value)
    return value


def ensure_private_directory(path: Path) -> None:
    """Create an application data directory without granting group/world access."""

    path.mkdir(mode=0o700, parents=True, exist_ok=True)


def ensure_private_file(path: Path) -> None:
    """Restrict a persisted local learning artifact on POSIX systems."""

    if os.name == "posix":
        path.chmod(0o600)


def write_private_text(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    ensure_private_file(path)


def _field(row: Any, name: str) -> object:
    try:
        return row[name]
    except (KeyError, TypeError):
        return getattr(row, name, "")


def _public_provider(source_type: str) -> str:
    if _PROVIDER_RE.fullmatch(source_type):
        return source_type.casefold()
    return "source"


def _string_value(value: object) -> str:
    if value is None:
        return ""
    return str(value)


__all__ = [
    "LOCAL_PATH_PLACEHOLDER",
    "ensure_private_directory",
    "ensure_private_file",
    "public_source_summary",
    "public_source_summary_for_input",
    "public_source_summary_from_stored",
    "redact_local_paths",
    "sanitize_outbound_payload",
    "sanitize_public_text",
    "write_private_text",
]
