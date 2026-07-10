from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from .models import CandidateIssue


@dataclass(slots=True)
class PrecheckConfig:
    language_tool_url: str | None = None
    timeout_seconds: float = 6.0


class Prechecker:
    def __init__(self, config: PrecheckConfig | None = None):
        self.config = config or PrecheckConfig()

    def check(self, text: str, input_id: int) -> list[CandidateIssue]:
        issues = local_precheck(text, input_id)
        if self.config.language_tool_url:
            try:
                issues.extend(language_tool_check(text, input_id, self.config))
            except OSError as exc:
                issues.append(
                    CandidateIssue(
                        input_id=input_id,
                        rule_id="LANGUAGE_TOOL_UNAVAILABLE",
                        category="tooling",
                        message=f"LanguageTool unavailable: {exc}",
                        offset=0,
                        length=0,
                        replacements=[],
                        confidence=0.1,
                        raw_payload={"error": str(exc)},
                    )
                )
        return dedupe_issues(issues)


def local_precheck(text: str, input_id: int) -> list[CandidateIssue]:
    rules = [
        (r"\bi\b", "EN_CAPITALIZE_I", "capitalization", "Capitalize the pronoun I.", ["I"], 0.95),
        (r"\bI has\b", "SUBJECT_VERB_AGREEMENT", "grammar", "Use have with I.", ["I have"], 0.95),
        (r"\bthere is many\b", "THERE_ARE_MANY", "grammar", "Use there are with plural nouns.", ["there are many"], 0.9),
        (r"\ba advices\b|\ban advices\b|\badvices\b", "UNCOUNTABLE_ADVICE", "grammar", "Advice is usually uncountable.", ["advice"], 0.9),
        (r"\bmore better\b", "DOUBLE_COMPARATIVE", "grammar", "Do not combine more with a comparative adjective.", ["better"], 0.92),
        (r"\bdiscuss about\b", "DISCUSS_TRANSITIVE", "collocation", "Discuss is transitive and does not need about.", ["discuss"], 0.88),
        (r"\bdepend of\b", "DEPEND_ON", "collocation", "Use depend on.", ["depend on"], 0.88),
        (r"\bin my local\b", "LOCAL_MACHINE", "naturalness", "Use locally or on my machine.", ["locally", "on my machine"], 0.82),
        (r"\bI meet (a|the) problem\b", "RUN_INTO_PROBLEM", "naturalness", "Use run into a problem for technical issues.", ["I ran into a problem"], 0.84),
        (r"\blet me know your thought\b", "PLURAL_THOUGHTS", "naturalness", "Use thoughts when asking for feedback.", ["let me know your thoughts"], 0.84),
        (r"\bHow to [a-z]", "QUESTION_FRAGMENT", "clarity", "Turn how to fragments into full questions.", [], 0.78),
        (r"\s{2,}", "DOUBLE_SPACE", "style", "Avoid repeated spaces.", [" "], 0.55),
    ]
    issues: list[CandidateIssue] = []
    for pattern, rule_id, category, message, replacements, confidence in rules:
        flags = 0 if rule_id == "EN_CAPITALIZE_I" else re.IGNORECASE
        for match in re.finditer(pattern, text, flags=flags):
            issues.append(
                CandidateIssue(
                    input_id=input_id,
                    rule_id=rule_id,
                    category=category,
                    message=message,
                    offset=match.start(),
                    length=match.end() - match.start(),
                    replacements=replacements,
                    confidence=confidence,
                    raw_payload={"source": "local-rule"},
                )
            )
    return issues


def language_tool_check(text: str, input_id: int, config: PrecheckConfig) -> list[CandidateIssue]:
    url = config.language_tool_url.rstrip("/") + "/v2/check"
    payload = urllib.parse.urlencode({"text": text, "language": "en-US"}).encode("utf-8")
    request = urllib.request.Request(url, data=payload, method="POST")
    with urllib.request.urlopen(request, timeout=config.timeout_seconds) as response:
        data = json.loads(response.read().decode("utf-8"))

    issues: list[CandidateIssue] = []
    for match in data.get("matches", []):
        rule = match.get("rule", {})
        replacements = [item.get("value", "") for item in match.get("replacements", []) if item.get("value")]
        issues.append(
            CandidateIssue(
                input_id=input_id,
                rule_id=rule.get("id", "LANGUAGE_TOOL_RULE"),
                category=rule.get("category", {}).get("id", "language-tool"),
                message=match.get("message", ""),
                offset=int(match.get("offset", 0)),
                length=int(match.get("length", 0)),
                replacements=replacements[:5],
                confidence=0.75,
                raw_payload={"source": "language-tool", "raw": compact_match(match)},
            )
        )
    return issues


def compact_match(match: dict[str, Any]) -> dict[str, Any]:
    return {
        "message": match.get("message"),
        "shortMessage": match.get("shortMessage"),
        "offset": match.get("offset"),
        "length": match.get("length"),
        "rule": match.get("rule"),
    }


def dedupe_issues(issues: list[CandidateIssue]) -> list[CandidateIssue]:
    seen: set[tuple[str, int, int]] = set()
    deduped: list[CandidateIssue] = []
    for issue in sorted(issues, key=lambda item: (-item.confidence, item.offset, item.rule_id)):
        key = (issue.rule_id, issue.offset, issue.length)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(issue)
    return deduped
