from __future__ import annotations

import json
import re
from typing import Any

from .models import LearningEvent


def analyze_input(input_row: Any, candidate_rows: list[Any]) -> list[LearningEvent]:
    text = input_row["text"]
    source_summary = f"{input_row['source_type']}:{input_row['session_id']}:{input_row['source_id']}@{input_row['source_path']}"
    candidates = [candidate_from_row(row) for row in candidate_rows]
    events: list[LearningEvent] = []
    seen_rules: set[str] = set()

    for candidate in candidates:
        event = event_from_candidate(int(input_row["id"]), text, candidate, source_summary)
        if event and event.reusable_rule not in seen_rules:
            seen_rules.add(event.reusable_rule)
            events.append(event)

    for rule in naturalness_rules():
        if re.search(rule["pattern"], text, flags=re.IGNORECASE) and rule["reusable_rule"] not in seen_rules:
            seen_rules.add(rule["reusable_rule"])
            events.append(
                LearningEvent(
                    input_id=int(input_row["id"]),
                    original_text=text,
                    natural_text=rule["natural"](text),
                    issue_type=rule["issue_type"],
                    explanation=rule["explanation"],
                    reusable_rule=rule["reusable_rule"],
                    similar_expressions=rule["similar_expressions"],
                    practice_type=rule["practice_type"],
                    severity=rule["severity"],
                    review_priority=rule["priority"],
                    output_markdown=True,
                    output_anki=rule["priority"] >= 4,
                    source_summary=source_summary,
                )
            )

    return [event for event in events if not event.ignored]


def candidate_from_row(row: Any) -> dict[str, object]:
    replacements = row["replacements"]
    if isinstance(replacements, str):
        replacements = json.loads(replacements)
    return {
        "rule_id": row["rule_id"],
        "category": row["category"],
        "message": row["message"],
        "offset": row["offset"],
        "length": row["length"],
        "replacements": replacements,
        "confidence": row["confidence"],
    }


def event_from_candidate(input_id: int, text: str, candidate: dict[str, object], source_summary: str) -> LearningEvent | None:
    rule_id = str(candidate["rule_id"])
    if rule_id == "LANGUAGE_TOOL_UNAVAILABLE":
        return None
    if rule_id == "DOUBLE_SPACE":
        return None

    replacements = list(candidate.get("replacements", []))
    natural = apply_replacement(text, int(candidate["offset"]), int(candidate["length"]), replacements[0] if replacements else "")
    catalog = candidate_catalog().get(rule_id)
    if not catalog:
        catalog = {
            "issue_type": str(candidate["category"]),
            "explanation": str(candidate["message"]),
            "reusable_rule": str(candidate["message"]),
            "similar_expressions": [],
            "practice_type": "rewrite",
            "severity": 2,
            "priority": max(1.0, float(candidate["confidence"]) * 4),
        }

    return LearningEvent(
        input_id=input_id,
        original_text=text,
        natural_text=natural or text,
        issue_type=str(catalog["issue_type"]),
        explanation=str(catalog["explanation"]),
        reusable_rule=str(catalog["reusable_rule"]),
        similar_expressions=list(catalog["similar_expressions"]),
        practice_type=str(catalog["practice_type"]),
        severity=int(catalog["severity"]),
        review_priority=float(catalog["priority"]),
        output_markdown=True,
        output_anki=float(catalog["priority"]) >= 4,
        source_summary=source_summary,
    )


def apply_replacement(text: str, offset: int, length: int, replacement: str) -> str:
    if not replacement or offset < 0 or length <= 0:
        return text
    return text[:offset] + replacement + text[offset + length :]


def candidate_catalog() -> dict[str, dict[str, object]]:
    return {
        "EN_CAPITALIZE_I": {
            "issue_type": "capitalization",
            "explanation": "The pronoun I should be capitalized in English.",
            "reusable_rule": "Always write the standalone pronoun I in uppercase.",
            "similar_expressions": ["I think", "I ran into", "I would like to"],
            "practice_type": "micro-rewrite",
            "severity": 2,
            "priority": 2.5,
        },
        "SUBJECT_VERB_AGREEMENT": {
            "issue_type": "grammar",
            "explanation": "I takes have, not has.",
            "reusable_rule": "Use I have for first-person possession or experience.",
            "similar_expressions": ["I have a question.", "I have run into an issue."],
            "practice_type": "sentence-rewrite",
            "severity": 4,
            "priority": 5.0,
        },
        "THERE_ARE_MANY": {
            "issue_type": "grammar",
            "explanation": "Plural nouns need there are instead of there is.",
            "reusable_rule": "Use there are before plural countable nouns.",
            "similar_expressions": ["There are several options.", "There are many edge cases."],
            "practice_type": "sentence-rewrite",
            "severity": 3,
            "priority": 4.2,
        },
        "UNCOUNTABLE_ADVICE": {
            "issue_type": "grammar",
            "explanation": "Advice is usually uncountable, so it does not take a or plural s.",
            "reusable_rule": "Use advice as an uncountable noun, or say a piece of advice.",
            "similar_expressions": ["Could you give me some advice?", "This is useful advice."],
            "practice_type": "collocation-drill",
            "severity": 3,
            "priority": 4.0,
        },
        "DOUBLE_COMPARATIVE": {
            "issue_type": "grammar",
            "explanation": "Better already contains the comparative meaning.",
            "reusable_rule": "Do not use more before better.",
            "similar_expressions": ["This approach is better.", "The new version is more stable."],
            "practice_type": "sentence-rewrite",
            "severity": 3,
            "priority": 4.0,
        },
        "DISCUSS_TRANSITIVE": {
            "issue_type": "collocation",
            "explanation": "Discuss is transitive and usually takes a direct object.",
            "reusable_rule": "Say discuss the issue, not discuss about the issue.",
            "similar_expressions": ["Let's discuss the tradeoff.", "We can talk about the issue."],
            "practice_type": "collocation-drill",
            "severity": 3,
            "priority": 4.3,
        },
        "DEPEND_ON": {
            "issue_type": "collocation",
            "explanation": "The verb depend usually takes on.",
            "reusable_rule": "Use depend on, not depend of.",
            "similar_expressions": ["It depends on the context.", "The result depends on the input."],
            "practice_type": "collocation-drill",
            "severity": 3,
            "priority": 4.2,
        },
        "LOCAL_MACHINE": {
            "issue_type": "naturalness",
            "explanation": "In technical English, locally or on my machine is more natural.",
            "reusable_rule": "Use locally or on my machine when describing local development behavior.",
            "similar_expressions": ["It works locally.", "It fails only on my machine."],
            "practice_type": "technical-scenario",
            "severity": 3,
            "priority": 4.1,
        },
        "RUN_INTO_PROBLEM": {
            "issue_type": "naturalness",
            "explanation": "Run into a problem is more idiomatic for encountering an issue.",
            "reusable_rule": "Use I ran into a problem instead of I meet a problem.",
            "similar_expressions": ["I ran into a problem while testing.", "I hit an issue during deployment."],
            "practice_type": "technical-scenario",
            "severity": 3,
            "priority": 4.2,
        },
        "PLURAL_THOUGHTS": {
            "issue_type": "naturalness",
            "explanation": "Thoughts is the usual plural form when asking for feedback.",
            "reusable_rule": "Ask for someone's thoughts when requesting feedback.",
            "similar_expressions": ["Let me know your thoughts.", "What do you think about this approach?"],
            "practice_type": "request-polishing",
            "severity": 2,
            "priority": 3.6,
        },
        "QUESTION_FRAGMENT": {
            "issue_type": "clarity",
            "explanation": "How to fragments can sound like notes instead of direct questions.",
            "reusable_rule": "Use How can I or How should I when asking a direct question.",
            "similar_expressions": ["How can I fix this?", "How should I structure the request?"],
            "practice_type": "question-rewrite",
            "severity": 3,
            "priority": 4.0,
        },
    }


def naturalness_rules() -> list[dict[str, object]]:
    return [
        {
            "pattern": r"\bCan you help me to\b",
            "natural": lambda text: re.sub(r"\bCan you help me to\b", "Could you help me", text, flags=re.IGNORECASE),
            "issue_type": "tone",
            "explanation": "Could you help me is a smoother request in collaborative technical writing.",
            "reusable_rule": "Use Could you help me plus a bare verb for a polite request.",
            "similar_expressions": ["Could you help me debug this?", "Could you help me understand the failure?"],
            "practice_type": "request-polishing",
            "severity": 2,
            "priority": 3.4,
        },
        {
            "pattern": r"\bI want to know\b",
            "natural": lambda text: re.sub(r"\bI want to know\b", "I'd like to understand", text, flags=re.IGNORECASE),
            "issue_type": "tone",
            "explanation": "I'd like to understand sounds more collaborative than I want to know.",
            "reusable_rule": "Use I'd like to understand when asking for an explanation.",
            "similar_expressions": ["I'd like to understand why this fails.", "Could you explain the tradeoff?"],
            "practice_type": "request-polishing",
            "severity": 2,
            "priority": 3.2,
        },
    ]
