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
        },
        "tools": [
            {
                "name": "check_text",
                "request": {"text": "string", "save": "boolean optional"},
                "response": {"events": "LearningEvent[]", "candidates": "CandidateIssue[]"},
                "errors": ["TEXT_NOT_ENGLISH_DOMINANT", "TEXT_EMPTY"],
            },
            {
                "name": "check_recent_user_english",
                "request": {"source": "codex|opencode|claude-code", "limit": "integer optional"},
                "response": {"latest_input": "sanitized input summary", "events": "LearningEvent[]"},
                "errors": ["NO_RECENT_INPUT", "SOURCE_NOT_ALLOWED"],
            },
            {
                "name": "recent_error_profile",
                "request": {"days": "integer optional", "limit": "integer optional"},
                "response": {"patterns": "ErrorPattern[]", "review_due": "ReviewState[]"},
                "errors": ["DATABASE_NOT_INITIALIZED"],
            },
            {
                "name": "daily_review",
                "request": {"date": "YYYY-MM-DD optional", "limit": "integer optional"},
                "response": {"markdown": "string with generated marker", "source_summary": "string[]"},
                "errors": ["NO_EVENTS"],
            },
            {
                "name": "short_practice",
                "request": {"rounds": "integer between 3 and 5 optional"},
                "response": {"pattern_id": "integer", "practice_markdown": "string"},
                "errors": ["NO_REVIEW_TARGET"],
            },
            {
                "name": "export_markdown",
                "request": {"kind": "daily_review|handbook", "date": "YYYY-MM-DD optional"},
                "response": {"path": "string", "generated_marker": "string"},
                "errors": ["EXPORT_FAILED"],
            },
        ],
    }


def contract_json() -> str:
    return json.dumps(contract(), ensure_ascii=False, indent=2)
