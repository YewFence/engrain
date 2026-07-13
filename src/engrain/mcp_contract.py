from __future__ import annotations

import json
from typing import Any


def contract() -> dict[str, Any]:
    spec = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "name": "engrain-local-agent",
        "version": "0.1.0",
        "privacy": {
            "default": "local-first",
            "history_access": "tools return sanitized summaries, not full raw chat logs",
            "generated_marker": "<!-- engrain:generated -->",
            "raw_history_policy": "never return full unsanitized chat history",
        },
        "schemas": {
            "CandidateIssue": {
                "input_id": "integer",
                "rule_id": "string",
                "category": "string",
                "message": "string",
                "offset": "integer",
                "length": "integer",
                "replacements": "string[]",
                "confidence": "number",
            },
            "LearningEvent": {
                "input_id": "integer",
                "original_text": "sanitized string",
                "natural_text": "string",
                "issue_type": "string",
                "explanation": "string",
                "reusable_rule": "string",
                "similar_expressions": "string[]",
                "practice_type": "string",
                "severity": "integer 1-5",
                "review_priority": "number",
                "source_summary": "sanitized source string",
                "pattern_key": "stable namespaced string",
            },
            "ErrorPattern": {
                "id": "integer",
                "signature": "string",
                "title": "string",
                "issue_type": "string",
                "reusable_rule": "string",
                "severity": "integer 1-5",
                "priority": "number",
                "trigger_count": "integer",
                "cooldown_until": "ISO-8601 string or null",
            },
            "ReviewState": {
                "object_type": "pattern|expression|scenario",
                "object_id": "integer",
                "stability": "number",
                "difficulty": "number",
                "due_at": "ISO-8601 string",
                "last_result": "again|hard|good|easy|null",
                "lapse_count": "integer",
            },
        },
        "tools": [
            {
                "name": "check_text",
                "request": {
                    "text": "string",
                    "save": "boolean optional default false",
                    "source_label": "string optional",
                },
                "response": {
                    "stored": "boolean",
                    "content_id": "integer or null",
                    "occurrence_id": "integer or null",
                    "events": "LearningEvent[]",
                    "candidates": "CandidateIssue[]",
                },
                "errors": ["TEXT_NOT_ENGLISH_DOMINANT", "TEXT_EMPTY"],
                "privacy": "The response may include only the current sanitized text and generated feedback.",
            },
            {
                "name": "check_recent_user_english",
                "request": {
                    "source": "codex|opencode|claude-code",
                    "path": "local path configured by the caller",
                    "limit": "integer optional default 1",
                },
                "response": {
                    "latest_input": "sanitized input summary",
                    "events": "LearningEvent[]",
                    "candidate_count": "integer",
                },
                "errors": ["NO_RECENT_INPUT", "SOURCE_NOT_ALLOWED"],
                "privacy": "The tool returns the selected sanitized user input, not surrounding raw conversation.",
            },
            {
                "name": "recent_error_profile",
                "request": {
                    "days": "integer optional default 14",
                    "limit": "integer optional default 10",
                },
                "response": {
                    "patterns": "ErrorPattern[]",
                    "review_due": "ReviewState[]",
                    "generated_at": "ISO-8601 string",
                },
                "errors": ["DATABASE_NOT_INITIALIZED"],
                "privacy": "The response contains aggregated patterns and review state, not raw historical messages.",
            },
            {
                "name": "daily_review",
                "request": {
                    "date": "YYYY-MM-DD optional",
                    "limit": "integer optional default 3",
                    "complete": "boolean optional default false",
                    "result": "again|hard|good|easy optional default good; used only when complete is true",
                },
                "response": {
                    "markdown": "string with generated marker",
                    "source_summary": "sanitized string[]",
                    "pattern_ids": "integer[]",
                    "observation_ids": "integer[]",
                    "completed": "boolean",
                    "result": "again|hard|good|easy or null",
                    "next_due_by_pattern": "map of pattern ID to ISO-8601 due time",
                },
                "errors": ["NO_DUE_PATTERNS"],
                "privacy": "Examples in the review are sanitized and limited to the selected patterns.",
            },
            {
                "name": "short_practice",
                "request": {
                    "rounds": "integer between 3 and 5 optional default 4",
                },
                "response": {
                    "session_id": "integer",
                    "pattern_id": "integer",
                    "practice_markdown": "string",
                },
                "errors": ["NO_REVIEW_TARGET"],
                "privacy": "The practice prompt includes only one target pattern and a few sanitized examples.",
            },
            {
                "name": "complete_practice",
                "request": {
                    "session_id": "integer",
                    "result": "again|hard|good|easy",
                },
                "response": {
                    "session_id": "integer",
                    "pattern_id": "integer",
                    "result": "again|hard|good|easy",
                    "next_due": "ISO-8601 string",
                },
                "errors": ["PRACTICE_SESSION_NOT_FOUND", "INVALID_REVIEW_RESULT"],
                "privacy": "Completion references one opaque local practice session and returns no source text.",
            },
            {
                "name": "export_markdown",
                "request": {
                    "kind": "daily_review|weekly_review|handbook",
                    "date": "YYYY-MM-DD optional",
                    "limit": "integer optional",
                },
                "response": {
                    "path": "string",
                    "generated_marker": "string",
                    "source_summary": "sanitized string[]",
                },
                "errors": ["EXPORT_FAILED"],
                "privacy": "Exported Markdown carries the generated marker so later imports can skip it.",
            },
        ],
    }
    _attach_json_schemas(spec)
    return spec


def _attach_json_schemas(spec: dict[str, Any]) -> None:
    schemas = spec["schemas"]
    schemas["LearningEventSchema"] = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "original_text",
            "natural_text",
            "issue_type",
            "explanation",
            "reusable_rule",
            "pattern_key",
            "severity",
            "review_priority",
        ],
        "properties": {
            "original_text": {"type": "string"},
            "natural_text": {"type": "string"},
            "issue_type": {"type": "string"},
            "explanation": {"type": "string"},
            "reusable_rule": {"type": "string"},
            "pattern_key": {"type": "string", "minLength": 3, "maxLength": 128},
            "similar_expressions": {"type": "array", "items": {"type": "string"}},
            "practice_type": {"type": "string"},
            "severity": {"type": "integer", "minimum": 1, "maximum": 5},
            "review_priority": {"type": "number", "minimum": 0, "maximum": 5},
            "source_summary": {"type": "string", "pattern": "^[a-z0-9._-]+#[0-9a-f]{16}$"},
        },
    }

    tool_schemas: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
        "check_text": (
            _object_schema(
                {"text": {"type": "string", "minLength": 1}},
                required=["text"],
                optional={
                    "save": {"type": "boolean", "default": False},
                    "source_label": {"type": "string"},
                },
            ),
            _object_schema(
                {
                    "stored": {"type": "boolean"},
                    "content_id": {"type": ["integer", "null"]},
                    "occurrence_id": {"type": ["integer", "null"]},
                    "events": {"type": "array", "items": {"$ref": "#/$defs/LearningEventSchema"}},
                    "candidates": {"type": "array", "items": {"type": "object"}},
                },
                required=["stored", "events", "candidates"],
            ),
        ),
        "check_recent_user_english": (
            _object_schema(
                {
                    "source": {"enum": ["codex", "opencode", "claude-code"]},
                    "path": {"type": "string", "minLength": 1},
                },
                required=["source", "path"],
                optional={"limit": {"type": "integer", "minimum": 1, "default": 1}},
            ),
            _object_schema(
                {
                    "latest_input": {"$ref": "#/$defs/InputSummarySchema"},
                    "events": {
                        "type": "array",
                        "items": {"$ref": "#/$defs/LearningEventSchema"},
                    },
                    "candidate_count": {"type": "integer", "minimum": 0},
                },
                required=["latest_input", "events", "candidate_count"],
            ),
        ),
        "recent_error_profile": (
            _object_schema(
                {},
                optional={
                    "days": {"type": "integer", "minimum": 1, "default": 14},
                    "limit": {"type": "integer", "minimum": 1, "default": 10},
                },
            ),
            _object_schema(
                {
                    "patterns": {
                        "type": "array",
                        "items": {"$ref": "#/$defs/ErrorPatternSchema"},
                    },
                    "review_due": {
                        "type": "array",
                        "items": {"$ref": "#/$defs/ReviewStateSchema"},
                    },
                    "generated_at": {"type": "string", "format": "date-time"},
                },
                required=["patterns", "review_due", "generated_at"],
            ),
        ),
        "daily_review": (
            _object_schema(
                {},
                optional={
                    "date": {"type": "string", "format": "date"},
                    "limit": {"type": "integer", "minimum": 1, "default": 3},
                    "complete": {"type": "boolean", "default": False},
                    "result": {
                        "type": "string",
                        "enum": ["again", "hard", "good", "easy"],
                        "default": "good",
                    },
                },
            ),
            _object_schema(
                {
                    "markdown": {"type": "string"},
                    "source_summary": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "pattern_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                    },
                    "observation_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                    },
                    "completed": {"type": "boolean"},
                    "result": {
                        "type": ["string", "null"],
                        "enum": ["again", "hard", "good", "easy", None],
                    },
                    "next_due_by_pattern": {
                        "type": "object",
                        "additionalProperties": {"type": "string", "format": "date-time"},
                    },
                },
                required=[
                    "markdown",
                    "source_summary",
                    "pattern_ids",
                    "observation_ids",
                    "completed",
                    "result",
                    "next_due_by_pattern",
                ],
            ),
        ),
        "short_practice": (
            _object_schema(
                {},
                optional={"rounds": {"type": "integer", "minimum": 3, "maximum": 5, "default": 4}},
            ),
            _object_schema(
                {
                    "session_id": {"type": "integer"},
                    "pattern_id": {"type": "integer"},
                    "practice_markdown": {"type": "string"},
                },
                required=["session_id", "pattern_id", "practice_markdown"],
            ),
        ),
        "complete_practice": (
            _object_schema(
                {
                    "session_id": {"type": "integer", "minimum": 1},
                    "result": {"enum": ["again", "hard", "good", "easy"]},
                },
                required=["session_id", "result"],
            ),
            _object_schema(
                {
                    "session_id": {"type": "integer"},
                    "pattern_id": {"type": "integer"},
                    "result": {"enum": ["again", "hard", "good", "easy"]},
                    "next_due": {"type": "string", "format": "date-time"},
                },
                required=["session_id", "pattern_id", "result", "next_due"],
            ),
        ),
        "export_markdown": (
            _object_schema(
                {"kind": {"enum": ["daily_review", "weekly_review", "handbook"]}},
                required=["kind"],
                optional={
                    "date": {"type": "string", "format": "date"},
                    "limit": {"type": "integer", "minimum": 1},
                },
            ),
            _object_schema(
                {
                    "path": {"type": "string"},
                    "generated_marker": {"type": "string"},
                    "source_summary": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                },
                required=["path", "generated_marker", "source_summary"],
            ),
        ),
    }

    for tool in spec["tools"]:
        input_schema, output_schema = tool_schemas.get(
            tool["name"],
            ({"type": "object", "additionalProperties": False}, {"type": "object"}),
        )
        tool["inputSchema"] = input_schema
        tool["outputSchema"] = output_schema
    spec["$defs"] = {
        "LearningEventSchema": schemas["LearningEventSchema"],
        "InputSummarySchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["text", "source_summary", "occurred_at"],
            "properties": {
                "text": {"type": "string"},
                "source_summary": {"type": "string"},
                "occurred_at": {"type": "string", "format": "date-time"},
            },
        },
        "ErrorPatternSchema": {
            "type": "object",
            "additionalProperties": True,
            "required": ["id", "pattern_key", "title", "issue_type", "trigger_count"],
            "properties": {
                "id": {"type": "integer"},
                "pattern_key": {"type": "string"},
                "title": {"type": "string"},
                "issue_type": {"type": "string"},
                "reusable_rule": {"type": "string"},
                "severity": {"type": "integer", "minimum": 1, "maximum": 5},
                "priority": {"type": "number"},
                "trigger_count": {"type": "integer", "minimum": 0},
                "cooldown_until": {"type": ["string", "null"], "format": "date-time"},
            },
        },
        "ReviewStateSchema": {
            "type": "object",
            "additionalProperties": True,
            "required": ["object_type", "object_id", "due_at"],
            "properties": {
                "object_type": {"enum": ["pattern", "expression", "scenario"]},
                "object_id": {"type": "integer"},
                "stability": {"type": "number", "minimum": 0},
                "difficulty": {"type": "number", "minimum": 0},
                "due_at": {"type": "string", "format": "date-time"},
                "last_result": {
                    "type": ["string", "null"],
                    "enum": ["again", "hard", "good", "easy", None],
                },
                "lapse_count": {"type": "integer", "minimum": 0},
            },
        },
    }


def _object_schema(
    properties: dict[str, Any],
    *,
    required: list[str] | None = None,
    optional: dict[str, Any] | None = None,
) -> dict[str, Any]:
    all_properties = {**properties, **(optional or {})}
    schema: dict[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "properties": all_properties,
    }
    if required:
        schema["required"] = required
    return schema


def contract_json() -> str:
    return json.dumps(contract(), ensure_ascii=False, indent=2)
