from __future__ import annotations

import hashlib
import re
from dataclasses import replace

from .models import InputRecord

GENERATED_MARKER = "<!-- engrain:generated -->"

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
URL_RE = re.compile(r"https?://[^\s)>\]]+|www\.[^\s)>\]]+")
KEY_RE = re.compile(
    r"\b(?:sk|pk|ghp|gho|github_pat|xoxb|AKIA|AIza)[A-Za-z0-9_\-]{12,}\b",
    re.IGNORECASE,
)
ASSIGNMENT_SECRET_RE = re.compile(
    r"\b([A-Za-z_]*(?:token|secret|password|apikey|api_key|key)[A-Za-z_]*)\s*=\s*([^\s,;]+)",
    re.IGNORECASE,
)
UNIX_PATH_RE = re.compile(r"(?<!\w)/(?:Users|home|var|tmp|private|mnt|opt)/[^\s,;:]+")
WINDOWS_PATH_RE = re.compile(r"\b[A-Za-z]:\\[^\s,;]+")


def normalize_text(text: str) -> str:
    text = text.replace("\u00a0", " ")
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"`[^`]+`", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def is_generated_content(text: str) -> bool:
    return GENERATED_MARKER in text or "engrain generated" in text.lower()


def redact_sensitive(text: str) -> tuple[str, bool]:
    changed = False

    def repl(label: str):
        seen: dict[str, str] = {}

        def inner(match: re.Match[str]) -> str:
            nonlocal changed
            value = match.group(0)
            if value not in seen:
                seen[value] = f"<{label}_{len(seen) + 1}>"
            changed = True
            return seen[value]

        return inner

    def redact_assignment(match: re.Match[str]) -> str:
        nonlocal changed
        changed = True
        return f"{match.group(1)}=<SECRET_1>"

    text = ASSIGNMENT_SECRET_RE.sub(redact_assignment, text)
    text = EMAIL_RE.sub(repl("EMAIL"), text)
    text = URL_RE.sub(repl("URL"), text)
    text = KEY_RE.sub(repl("SECRET"), text)
    text = UNIX_PATH_RE.sub(repl("PATH"), text)
    text = WINDOWS_PATH_RE.sub(repl("PATH"), text)
    return text, changed


def is_english_dominant(text: str) -> bool:
    cleaned = normalize_text(text)
    if len(cleaned) < 12:
        return False
    latin_words = re.findall(r"\b[A-Za-z][A-Za-z'’-]*\b", cleaned)
    cjk_chars = re.findall(r"[\u3400-\u9fff]", cleaned)
    if len(latin_words) < 3:
        return False
    latin_chars = sum(len(word) for word in latin_words)
    total_signal = latin_chars + len(cjk_chars) * 2
    if total_signal == 0:
        return False
    if latin_chars / total_signal < 0.62:
        return False
    return True


def content_hash(text: str) -> str:
    # Case is part of English correctness (for example ``i`` versus ``I``),
    # so analysis-cache identity must preserve it.
    normalized = normalize_text(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def legacy_content_hash(text: str) -> str:
    """Return the pre-v2 case-insensitive hash for lazy database adoption."""

    normalized = normalize_text(text).casefold()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def prepare_input(record: InputRecord) -> InputRecord | None:
    if is_generated_content(record.text):
        return None

    text = normalize_text(record.text)
    if not is_english_dominant(text):
        return None

    redacted, changed = redact_sensitive(text)
    redacted = normalize_text(redacted)
    return replace(
        record,
        text=redacted,
        desensitized=True,
        content_hash=content_hash(redacted),
        metadata={**record.metadata, "redacted": changed},
    )
