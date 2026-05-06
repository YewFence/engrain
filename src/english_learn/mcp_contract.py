from __future__ import annotations

import json
from typing import Any


def contract() -> dict[str, Any]:
    return {
        "name": "english-learn-local-agent",
        "version": "0.1.0",
        "privacy": {
            "default": "local-first",
            "history_access": "tools return sanitized summaries, not full raw chat logs",
            "generated_marker": "<!-- english-learn:generated -->",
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
                    "input": "sanitized input summary or null",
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
                    "cooldown_days": "integer optional default 3",
                },
                "response": {
                    "markdown": "string with generated marker",
                    "source_summary": "sanitized string[]",
                    "reviewed_pattern_ids": "integer[]",
                },
                "errors": ["NO_EVENTS"],
                "privacy": "Examples in the review are sanitized and limited to the selected patterns.",
            },
            {
                "name": "short_practice",
                "request": {
                    "rounds": "integer between 3 and 5 optional default 4",
                    "result": "again|hard|good|easy optional",
                },
                "response": {
                    "pattern_id": "integer",
                    "practice_markdown": "string",
                    "recorded_result": "again|hard|good|easy|null",
                },
                "errors": ["NO_REVIEW_TARGET"],
                "privacy": "The practice prompt includes only one target pattern and a few sanitized examples.",
            },
            {
                "name": "export_markdown",
                "request": {
                    "kind": "daily_review|handbook",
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


def contract_json() -> str:
    return json.dumps(contract(), ensure_ascii=False, indent=2)
