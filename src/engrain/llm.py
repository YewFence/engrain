from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from .models import CandidateIssue, LearningEvent


class LLMAnalyzerError(RuntimeError):
    pass


@dataclass(slots=True)
class OpenAIAnalyzerConfig:
    api_key: str
    model: str
    base_url: str = "https://api.openai.com/v1"
    timeout_seconds: float = 600.0


class OpenAIChatAnalyzer:
    def __init__(self, config: OpenAIAnalyzerConfig):
        self.config = config

    def analyze(self, input_row: Any, candidate_rows: list[Any]) -> list[LearningEvent]:
        payload = self._request_payload(input_row, candidate_rows)
        data = post_openai_chat_completions(self.config, payload)
        content = first_message_content(data)
        parsed = parse_json_object(content)
        events = parsed.get("events")
        if not isinstance(events, list):
            raise LLMAnalyzerError("OpenAI analyzer response must contain an events array")
        return events_from_payload(input_row, events)

    def _request_payload(self, input_row: Any, candidate_rows: list[Any]) -> dict[str, Any]:
        text = input_row["text"]
        source_summary = source_summary_for_input(input_row)
        return {
            "model": self.config.model,
            "temperature": 0.2,
            "stream": True,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt(),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "sanitized_user_text": text,
                            "source_summary": source_summary,
                            "candidate_issues": [candidate_payload(row) for row in candidate_rows],
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
        }


def post_openai_chat_completions(config: OpenAIAnalyzerConfig, payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("stream"):
        return stream_openai_chat_completions(config, payload)
    url = config.base_url.rstrip("/") + "/chat/completions"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {config.api_key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=config.timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise LLMAnalyzerError(f"OpenAI analyzer HTTP {exc.code}: {detail}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise LLMAnalyzerError(f"OpenAI analyzer request failed: {exc}") from exc


def stream_openai_chat_completions(config: OpenAIAnalyzerConfig, payload: dict[str, Any]) -> dict[str, Any]:
    url = config.base_url.rstrip("/") + "/chat/completions"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {config.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=config.timeout_seconds) as response:
            content = message_content_from_sse_lines(iter(response))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise LLMAnalyzerError(f"OpenAI analyzer HTTP {exc.code}: {detail}") from exc
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise LLMAnalyzerError(f"OpenAI analyzer request failed: {exc}") from exc

    if not content.strip():
        raise LLMAnalyzerError("OpenAI analyzer streamed no message content")
    return {"choices": [{"message": {"content": content}}]}


def message_content_from_sse_lines(lines: Any) -> str:
    chunks: list[str] = []
    finished = False
    finish_reason = None
    for raw_line in lines:
        line = raw_line.decode("utf-8").strip()
        if not line or line.startswith(":"):
            continue
        if not line.startswith("data:"):
            continue
        data = line.removeprefix("data:").strip()
        if data == "[DONE]":
            finished = True
            break
        event = json.loads(data)
        reason = first_choice_finish_reason(event)
        if reason is not None:
            finish_reason = reason
        delta = first_choice_delta(event)
        content = delta.get("content")
        if isinstance(content, str):
            chunks.append(content)
    if not finished:
        raise LLMAnalyzerError("OpenAI analyzer stream ended before [DONE]")
    if finish_reason not in {None, "stop"}:
        raise LLMAnalyzerError(f"OpenAI analyzer stream finished with {finish_reason}")
    return "".join(chunks)


def first_choice_delta(event: dict[str, Any]) -> dict[str, Any]:
    choices = event.get("choices")
    if not isinstance(choices, list) or not choices:
        return {}
    first = choices[0]
    if not isinstance(first, dict):
        return {}
    delta = first.get("delta")
    return delta if isinstance(delta, dict) else {}


def first_choice_finish_reason(event: dict[str, Any]) -> str | None:
    choices = event.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, dict):
        return None
    reason = first.get("finish_reason")
    return reason if isinstance(reason, str) else None


def first_message_content(data: dict[str, Any]) -> str:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LLMAnalyzerError("OpenAI analyzer response has no choices")
    first = choices[0]
    if not isinstance(first, dict):
        raise LLMAnalyzerError("OpenAI analyzer choice is invalid")
    message = first.get("message")
    if not isinstance(message, dict):
        raise LLMAnalyzerError("OpenAI analyzer choice has no message")
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise LLMAnalyzerError("OpenAI analyzer message has no JSON content")
    return content


def parse_json_object(content: str) -> dict[str, Any]:
    try:
        value = json.loads(content)
    except json.JSONDecodeError as exc:
        raise LLMAnalyzerError(f"OpenAI analyzer returned invalid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise LLMAnalyzerError("OpenAI analyzer JSON response must be an object")
    return value


def events_from_payload(input_row: Any, items: list[Any]) -> list[LearningEvent]:
    events: list[LearningEvent] = []
    seen_rules: set[str] = set()
    source_summary = source_summary_for_input(input_row)
    original_text = input_row["text"]
    for item in items:
        if not isinstance(item, dict):
            continue
        event = event_from_payload_item(int(input_row["id"]), original_text, source_summary, item)
        if not event or event.ignored:
            continue
        signature = event.reusable_rule.lower().strip()
        if signature in seen_rules:
            continue
        seen_rules.add(signature)
        events.append(event)
    return events


def event_from_payload_item(
    input_id: int,
    original_text: str,
    source_summary: str,
    item: dict[str, Any],
) -> LearningEvent | None:
    ignored = bool(item.get("ignored", False))
    issue_type = clean_string(item.get("issue_type")) or "naturalness"
    reusable_rule = clean_string(item.get("reusable_rule"))
    explanation = clean_string(item.get("explanation"))
    if not ignored and (not reusable_rule or not explanation):
        return None

    return LearningEvent(
        input_id=input_id,
        original_text=clean_string(item.get("original_text")) or original_text,
        natural_text=clean_string(item.get("natural_text")) or original_text,
        issue_type=issue_type,
        explanation=explanation or "The model marked this item as low-value.",
        reusable_rule=reusable_rule or "Ignore low-value issue.",
        similar_expressions=string_list(item.get("similar_expressions")),
        practice_type=clean_string(item.get("practice_type")) or "rewrite",
        severity=clamp_int(item.get("severity"), 1, 5, default=2),
        review_priority=clamp_float(item.get("review_priority"), 0.0, 5.0, default=1.0),
        output_markdown=bool(item.get("output_markdown", not ignored)),
        output_anki=bool(item.get("output_anki", False)),
        source_summary=source_summary,
        generated_by="openai-chat-completions",
        ignored=ignored,
    )


def candidate_payload(row: Any) -> dict[str, Any]:
    replacements = row["replacements"]
    if isinstance(replacements, str):
        try:
            replacements = json.loads(replacements)
        except json.JSONDecodeError:
            replacements = []
    raw_payload = row["raw_payload"]
    if isinstance(raw_payload, str):
        try:
            raw_payload = json.loads(raw_payload)
        except json.JSONDecodeError:
            raw_payload = {}
    return {
        "rule_id": row["rule_id"],
        "category": row["category"],
        "message": row["message"],
        "offset": row["offset"],
        "length": row["length"],
        "replacements": replacements if isinstance(replacements, list) else [],
        "confidence": row["confidence"],
        "raw_payload": raw_payload if isinstance(raw_payload, dict) else {},
    }


def source_summary_for_input(input_row: Any) -> str:
    return f"{input_row['source_type']}:{input_row['session_id']}:{input_row['source_id']}@{input_row['source_path']}"


def system_prompt() -> str:
    return (
        "You are a local-first English writing coach. Analyze only the sanitized text provided by the user. "
        "Use candidate issues as signals, not as final truth. Return compact JSON only. "
        "The JSON object must be {\"events\":[...]}. Each event must include original_text, natural_text, "
        "issue_type, explanation, reusable_rule, similar_expressions, practice_type, severity, review_priority, "
        "output_markdown, output_anki, and ignored. Keep only high-value, reusable issues. "
        "Mark low-value or false-positive issues as ignored true."
    )


def clean_string(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.strip().split())


def string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for item in value:
        text = clean_string(item)
        if text:
            items.append(text)
    return items[:8]


def clamp_int(value: Any, minimum: int, maximum: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def clamp_float(value: Any, minimum: float, maximum: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


__all__ = [
    "LLMAnalyzerError",
    "OpenAIAnalyzerConfig",
    "OpenAIChatAnalyzer",
    "message_content_from_sse_lines",
]
