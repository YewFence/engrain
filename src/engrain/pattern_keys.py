from __future__ import annotations

import hashlib
import re
from typing import Any


_PATTERN_KEY_RE = re.compile(r"[a-z0-9][a-z0-9._:-]{2,127}")


def canonical_pattern_key(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().casefold().replace("_", "-")
    normalized = re.sub(r"[^a-z0-9._:-]+", "-", normalized).strip("-.:_")
    if not _PATTERN_KEY_RE.fullmatch(normalized):
        return None
    return normalized


def candidate_pattern_key(rule_id: str, raw_payload: Any = None) -> str:
    source = ""
    if isinstance(raw_payload, dict):
        source = str(raw_payload.get("source", "")).casefold()
    namespace = "languagetool" if source == "language-tool" else "engrain"
    normalized_rule = canonical_pattern_key(rule_id) or _slug_hash(rule_id)
    return f"{namespace}:{normalized_rule}"


def provisional_pattern_key(issue_type: object, reusable_rule: object) -> str:
    issue = str(issue_type).strip().casefold()
    rule = " ".join(str(reusable_rule).strip().casefold().split())
    digest = hashlib.sha256(f"{issue}\x00{rule}".encode("utf-8")).hexdigest()[:24]
    return f"provisional:{digest}"


def resolved_pattern_key(
    explicit_key: object,
    issue_type: object,
    reusable_rule: object,
    *,
    candidate_rule_id: object = None,
    candidate_source: object = None,
) -> str:
    explicit = canonical_pattern_key(explicit_key)
    if explicit:
        return explicit
    if isinstance(candidate_rule_id, str) and candidate_rule_id.strip():
        return candidate_pattern_key(
            candidate_rule_id,
            {"source": str(candidate_source or "")},
        )
    return provisional_pattern_key(issue_type, reusable_rule)


def _slug_hash(value: object) -> str:
    digest = hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:24]
    return f"rule-{digest}"


__all__ = [
    "candidate_pattern_key",
    "canonical_pattern_key",
    "provisional_pattern_key",
    "resolved_pattern_key",
]
