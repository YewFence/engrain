from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from .db import Store
from .llm import (
    LLMAnalyzerError,
    OpenAIAnalyzerConfig,
    first_message_content,
    parse_json_object,
    post_openai_chat_completions,
)
from .sanitize import GENERATED_MARKER


class WeeklyReviewError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class WeekWindow:
    start: date
    end: date
    previous_start: date
    previous_end: date

    def as_payload(self) -> dict[str, str]:
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "previous_start": self.previous_start.isoformat(),
            "previous_end": self.previous_end.isoformat(),
        }


def week_window(reference_day: str | None = None) -> WeekWindow:
    day = parse_reference_day(reference_day) if reference_day else datetime.now(UTC).date()
    start = day - timedelta(days=day.weekday())
    end = start + timedelta(days=7)
    previous_start = start - timedelta(days=7)
    return WeekWindow(start=start, end=end, previous_start=previous_start, previous_end=start)


def parse_reference_day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("week must use YYYY-MM-DD format") from exc


def weekly_stats(store: Store, week: str | None = None, limit: int = 10, example_limit: int = 2) -> dict[str, Any]:
    window = week_window(week)
    current_rows = store.pattern_stats_between(window.start.isoformat(), window.end.isoformat(), limit=max(limit * 4, 20))
    previous_rows = store.pattern_stats_between(
        window.previous_start.isoformat(),
        window.previous_end.isoformat(),
        limit=max(limit * 4, 20),
    )
    previous_by_id = {int(row["id"]): row for row in previous_rows}
    current_by_id = {int(row["id"]): row for row in current_rows}
    review_counts = store.review_counts_between(window.start.isoformat(), window.end.isoformat())

    focus_patterns = [
        pattern_payload(
            store,
            row,
            previous_count=int(previous_by_id.get(int(row["id"]), {}).get("event_count", 0)),
            review_counts=review_counts.get(int(row["id"]), empty_review_counts()),
            window=window,
            example_limit=example_limit,
        )
        for row in current_rows
    ]
    focus_patterns.sort(key=focus_score, reverse=True)

    improved_patterns = [
        pattern_delta_payload(
            row,
            current_count=int(current_by_id.get(int(row["id"]), {}).get("event_count", 0)),
        )
        for row in previous_rows
        if int(previous_by_id[int(row["id"])]["event_count"]) > int(current_by_id.get(int(row["id"]), {}).get("event_count", 0))
    ]
    improved_patterns.sort(key=lambda item: (item["reduction"], item["previous_event_count"], item["priority"]), reverse=True)

    reviewed_pattern_ids = list(review_counts.keys())
    reviewed_patterns = store.patterns_by_ids(reviewed_pattern_ids)
    review_struggles = [
        review_payload(reviewed_patterns[pattern_id], counts)
        for pattern_id, counts in review_counts.items()
        if pattern_id in reviewed_patterns and counts.get("again", 0) + counts.get("hard", 0) > 0
    ]
    review_struggles.sort(key=lambda item: (item["again"] * 2 + item["hard"], item["priority"]), reverse=True)

    total_reviews = sum(sum(counts.values()) for counts in review_counts.values())
    return {
        "week": window.as_payload(),
        "totals": {
            "event_count": sum(int(row["event_count"]) for row in current_rows),
            "pattern_count": len(current_rows),
            "review_count": total_reviews,
            "struggle_review_count": sum(counts.get("again", 0) + counts.get("hard", 0) for counts in review_counts.values()),
        },
        "focus_patterns": focus_patterns[:limit],
        "improved_patterns": improved_patterns[:limit],
        "review_struggles": review_struggles[:limit],
    }


def empty_review_counts() -> dict[str, int]:
    return {"again": 0, "hard": 0, "good": 0, "easy": 0}


def pattern_payload(
    store: Store,
    row: Any,
    previous_count: int,
    review_counts: dict[str, int],
    window: WeekWindow,
    example_limit: int,
) -> dict[str, Any]:
    event_count = int(row["event_count"])
    examples = [
        {
            "user": event["original_text"],
            "natural": event["natural_text"],
            "source": event["source_summary"],
        }
        for event in store.events_for_pattern_between(
            int(row["id"]),
            window.start.isoformat(),
            window.end.isoformat(),
            limit=example_limit,
        )
    ]
    return {
        "id": int(row["id"]),
        "title": row["title"],
        "issue_type": row["issue_type"],
        "reusable_rule": row["reusable_rule"],
        "severity": int(row["severity"]),
        "priority": round(float(row["priority"]), 2),
        "event_count": event_count,
        "previous_event_count": previous_count,
        "delta": event_count - previous_count,
        "review_results": {**empty_review_counts(), **review_counts},
        "examples": examples,
    }


def pattern_delta_payload(row: Any, current_count: int) -> dict[str, Any]:
    previous_count = int(row["event_count"])
    return {
        "id": int(row["id"]),
        "title": row["title"],
        "issue_type": row["issue_type"],
        "reusable_rule": row["reusable_rule"],
        "severity": int(row["severity"]),
        "priority": round(float(row["priority"]), 2),
        "event_count": current_count,
        "previous_event_count": previous_count,
        "delta": current_count - previous_count,
        "reduction": previous_count - current_count,
    }


def review_payload(row: Any, counts: dict[str, int]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "title": row["title"],
        "issue_type": row["issue_type"],
        "reusable_rule": row["reusable_rule"],
        "severity": int(row["severity"]),
        "priority": round(float(row["priority"]), 2),
        "again": int(counts.get("again", 0)),
        "hard": int(counts.get("hard", 0)),
        "good": int(counts.get("good", 0)),
        "easy": int(counts.get("easy", 0)),
    }


def focus_score(item: dict[str, Any]) -> float:
    review_results = item["review_results"]
    struggle = int(review_results.get("again", 0)) * 2 + int(review_results.get("hard", 0))
    growth = max(0, int(item["delta"]))
    return float(item["event_count"]) * 1.4 + growth * 0.9 + float(item["priority"]) + float(item["severity"]) + struggle


def weekly_stats_json(store: Store, week: str | None = None, limit: int = 10) -> str:
    return json.dumps(weekly_stats(store, week=week, limit=limit), ensure_ascii=False, indent=2)


def generate_weekly_review(
    store: Store,
    week: str | None = None,
    limit: int = 5,
    openai_config: OpenAIAnalyzerConfig | None = None,
) -> str:
    stats = weekly_stats(store, week=week, limit=limit)
    if openai_config:
        return render_weekly_review_openai(stats, openai_config)
    return render_weekly_review_template(stats)


def render_weekly_review_template(stats: dict[str, Any]) -> str:
    week = stats["week"]
    totals = stats["totals"]
    lines = [
        GENERATED_MARKER,
        f"# Weekly Review {week['start']} to {week['end']}",
        "",
        f"Generated at {datetime.now(UTC).replace(microsecond=0).isoformat()}",
        "",
        "This file is generated by english-learn. Do not import it as user writing.",
        "",
        "## Overview",
        "",
        f"Learning events: {totals['event_count']}",
        f"Active patterns: {totals['pattern_count']}",
        f"Review attempts: {totals['review_count']}",
        "",
    ]

    focus = stats["focus_patterns"]
    if not focus:
        lines.extend(["No learning events were found for this week.", ""])
        return "\n".join(lines)

    lines.extend(["## Focus Patterns", ""])
    for index, pattern in enumerate(focus[:3], start=1):
        delta = signed_number(int(pattern["delta"]))
        lines.extend(
            [
                f"### {index}. {pattern['title']}",
                "",
                f"Type: {pattern['issue_type']}",
                f"Rule: {pattern['reusable_rule']}",
                f"Events: {pattern['event_count']} ({delta} vs previous week)",
                f"Practice: {practice_direction(pattern)}",
                "",
            ]
        )
        for example in pattern["examples"][:2]:
            lines.extend(
                [
                    f"- User: {example['user']}",
                    f"- Natural: {example['natural']}",
                    "",
                ]
            )

    if stats["improved_patterns"]:
        lines.extend(["## Improved Signals", ""])
        for pattern in stats["improved_patterns"][:3]:
            lines.append(
                f"- {pattern['title']}: {pattern['previous_event_count']} to {pattern['event_count']} events"
            )
        lines.append("")

    if stats["review_struggles"]:
        lines.extend(["## Review Struggles", ""])
        for pattern in stats["review_struggles"][:3]:
            lines.append(f"- {pattern['title']}: again {pattern['again']}, hard {pattern['hard']}")
        lines.append("")

    lines.extend(
        [
            "## Next Week",
            "",
            next_week_plan(stats["focus_patterns"]),
            "",
        ]
    )
    return "\n".join(lines)


def signed_number(value: int) -> str:
    return f"+{value}" if value > 0 else str(value)


def practice_direction(pattern: dict[str, Any]) -> str:
    issue_type = str(pattern["issue_type"])
    rule = str(pattern["reusable_rule"])
    if issue_type in {"tone", "clarity"}:
        return f"Rewrite three real requests with this rule: {rule}"
    if issue_type in {"collocation", "naturalness"}:
        return f"Write three technical sentences with this rule: {rule}"
    return f"Rewrite two short examples with this rule: {rule}"


def next_week_plan(focus_patterns: list[dict[str, Any]]) -> str:
    if not focus_patterns:
        return "Keep importing real user English and run another review after more events accumulate."
    titles = ", ".join(pattern["title"] for pattern in focus_patterns[:2])
    return f"Keep practice narrow: focus on {titles}, and record review results after each practice."


def render_weekly_review_openai(stats: dict[str, Any], config: OpenAIAnalyzerConfig) -> str:
    payload = {
        "model": config.model,
        "temperature": 0.2,
        "stream": True,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": weekly_system_prompt()},
            {"role": "user", "content": json.dumps(stats, ensure_ascii=False)},
        ],
    }
    data = post_openai_chat_completions(config, payload)
    parsed = parse_json_object(first_message_content(data))
    markdown = parsed.get("markdown")
    if not isinstance(markdown, str) or not markdown.strip():
        raise LLMAnalyzerError("OpenAI weekly review response must contain a markdown string")
    markdown = markdown.strip()
    if GENERATED_MARKER not in markdown:
        markdown = f"{GENERATED_MARKER}\n{markdown}"
    if "Do not import it as user writing." not in markdown:
        markdown = markdown.replace(
            GENERATED_MARKER,
            f"{GENERATED_MARKER}\n\nThis file is generated by english-learn. Do not import it as user writing.",
            1,
        )
    return markdown


def weekly_system_prompt() -> str:
    return (
        "You are a local-first English learning coach. Write a concise weekly review in Markdown from the provided "
        "sanitized aggregate statistics only. Do not invent raw history or extra examples. The response must be a JSON "
        "object with one string field named markdown. Keep the review focused on three sections: Focus Patterns, "
        "Improved Signals, and Next Week. Mention only two or three high-value patterns. Include the generated marker "
        "if possible. Do not write a long grammar lesson."
    )


__all__ = [
    "WeeklyReviewError",
    "WeekWindow",
    "generate_weekly_review",
    "render_weekly_review_template",
    "weekly_stats",
    "weekly_stats_json",
    "week_window",
]
