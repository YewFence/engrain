from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .privacy import public_source_summary, public_source_summary_from_stored


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def json_default(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Unsupported JSON value: {type(value)!r}")


@dataclass(slots=True)
class InputRecord:
    source_type: str
    source_id: str
    source_path: str
    created_at: str
    session_id: str
    text: str
    context_tags: list[str] = field(default_factory=list)
    desensitized: bool = False
    analyzed: bool = False
    content_hash: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def source_summary(self) -> str:
        return public_source_summary(self.source_type, self.session_id, self.source_id, self.source_path)

    def source_key(self) -> str:
        identity_parts = [self.source_type, self.session_id, self.source_id]
        if not self.session_id and not self.source_id:
            identity_parts.append(self.source_path)
        identity = "\x1f".join(identity_parts)
        return hashlib.sha256(f"engrain-source-key-v2\x1f{identity}".encode("utf-8")).hexdigest()


@dataclass(slots=True)
class CandidateIssue:
    input_id: int
    rule_id: str
    category: str
    message: str
    offset: int
    length: int
    replacements: list[str] = field(default_factory=list)
    confidence: float = 0.5
    raw_payload: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class LearningEvent:
    input_id: int
    original_text: str
    natural_text: str
    issue_type: str
    explanation: str
    reusable_rule: str
    similar_expressions: list[str]
    practice_type: str
    severity: int
    review_priority: float
    output_markdown: bool
    output_anki: bool
    source_summary: str
    pattern_key: str = ""
    generated_by: str = "local-rule-analyzer"
    ignored: bool = False
    pattern_id: int | None = None

    def __post_init__(self) -> None:
        self.source_summary = public_source_summary_from_stored(self.source_summary)


@dataclass(slots=True)
class ErrorPattern:
    id: int
    pattern_key: str
    signature: str
    title: str
    issue_type: str
    reusable_rule: str
    severity: int
    priority: float
    trigger_count: int
    last_triggered_at: str
    cooldown_until: str | None


@dataclass(slots=True)
class ReviewState:
    object_type: str
    object_id: int
    stability: float = 1.0
    difficulty: float = 5.0
    due_at: str = field(default_factory=utc_now)
    last_reviewed_at: str | None = None
    last_result: str | None = None
    lapse_count: int = 0
    scheduler_name: str = "fsrs-6"
    fsrs_state: int = 1
    fsrs_step: int | None = None


@dataclass(frozen=True, slots=True)
class AnalysisSpec:
    analyzer: str
    analyzer_version: str
    model: str = ""
    prompt_version: str = "v1"
    schema_version: str = "v2"
    config_fingerprint: str = ""

    def run_key(self, input_id: int) -> str:
        identity = "\x1f".join(
            (
                str(input_id),
                self.analyzer,
                self.analyzer_version,
                self.model,
                self.prompt_version,
                self.schema_version,
                self.config_fingerprint,
            )
        )
        return hashlib.sha256(f"engrain-analysis-run-v1\x1f{identity}".encode("utf-8")).hexdigest()
