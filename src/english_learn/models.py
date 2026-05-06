from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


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
        path = self.source_path or "unknown"
        return f"{self.source_type}:{self.session_id}:{self.source_id}@{path}"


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
    generated_by: str = "local-rule-analyzer"
    ignored: bool = False
    pattern_id: int | None = None


@dataclass(slots=True)
class ErrorPattern:
    id: int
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
