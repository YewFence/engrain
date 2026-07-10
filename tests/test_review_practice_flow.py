from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from engrain.exporters import export_daily_review
from engrain.practice import complete_practice, start_practice
from engrain.review import complete_daily_review, generate_daily_review, prepare_daily_review


PATTERN = {
    "id": 7,
    "title": "Use a bare verb after help",
    "issue_type": "grammar",
    "reusable_rule": "Use a bare verb after help.",
    "priority": 4.5,
    "trigger_count": 2,
    "event_ids": "11,12",
}

EVENT = {
    "original_text": "Can you help me to fix this?",
    "natural_text": "Can you help me fix this?",
    "source_summary": "codex:session:message",
}


class ReviewStoreStub:
    def __init__(self, patterns: list[dict[str, Any]]) -> None:
        self.patterns = patterns
        self.review_queries: list[tuple[str | None, str | None]] = []
        self.example_queries: list[tuple[int, str, str, int]] = []
        self.reviewed: list[tuple[int, list[int]]] = []
        self.cooldowns: list[tuple[int, str]] = []

    def top_patterns_for_review(
        self,
        start_at: str | None,
        end_at: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        self.review_queries.append((start_at, end_at))
        expected = (
            "2026-05-07T00:00:00+00:00",
            "2026-05-08T00:00:00+00:00",
        )
        return self.patterns[:limit] if (start_at, end_at) == expected else []

    def events_for_pattern_between(
        self,
        pattern_id: int,
        start_date: str,
        end_date: str,
        limit: int,
    ) -> list[dict[str, str]]:
        self.example_queries.append((pattern_id, start_date, end_date, limit))
        return [EVENT]

    def mark_pattern_events_reviewed(
        self,
        pattern_id: int,
        *,
        observation_ids: list[int],
    ) -> None:
        self.reviewed.append((pattern_id, observation_ids))

    def set_pattern_cooldown(self, pattern_id: int, cooldown_until: str) -> None:
        self.cooldowns.append((pattern_id, cooldown_until))

    def complete_daily_review(
        self,
        items: Any,
        cooldown_until: str,
    ) -> tuple[int, ...]:
        completed: list[int] = []
        for pattern_id, observation_ids in items:
            selected = list(observation_ids)
            self.reviewed.append((pattern_id, selected))
            self.cooldowns.append((pattern_id, cooldown_until))
            completed.extend(selected)
        return tuple(completed)


class PracticeStoreStub:
    def __init__(self) -> None:
        self.next_session_id = 40
        self.sessions: dict[int, int] = {}
        self.completed: list[tuple[int, str]] = []

    def due_patterns(self, limit: int) -> list[dict[str, Any]]:
        return [PATTERN]

    def all_patterns(self, limit: int) -> list[dict[str, Any]]:
        return [PATTERN]

    def events_for_pattern(self, pattern_id: int, limit: int) -> list[dict[str, str]]:
        return [EVENT]

    def add_practice_session(self, pattern_id: int, prompt: str, rounds: int) -> int:
        self.next_session_id += 1
        self.sessions[self.next_session_id] = pattern_id
        return self.next_session_id

    def complete_practice_session(self, session_id: int, result: str) -> int | None:
        pattern_id = self.sessions.get(session_id)
        if pattern_id is not None:
            self.completed.append((session_id, result))
        return pattern_id


class ReviewPracticeFlowTest(unittest.TestCase):
    def test_daily_render_and_export_are_read_only(self) -> None:
        store = ReviewStoreStub([PATTERN])

        markdown = generate_daily_review(store, day="2026-05-07", limit=3, timezone="UTC")
        self.assertIn("Can you help me fix this?", markdown)
        self.assertEqual(store.reviewed, [])
        self.assertEqual(store.cooldowns, [])
        self.assertEqual(
            store.example_queries,
            [(7, "2026-05-07T00:00:00+00:00", "2026-05-08T00:00:00+00:00", 2)],
        )

        with tempfile.TemporaryDirectory() as tmp:
            path = export_daily_review(
                store,
                Path(tmp),
                day="2026-05-07",
                limit=3,
                timezone="UTC",
            )
            self.assertTrue(path.exists())
        self.assertEqual(store.reviewed, [])
        self.assertEqual(store.cooldowns, [])

    def test_empty_day_does_not_fall_back_to_other_dates(self) -> None:
        store = ReviewStoreStub([PATTERN])

        markdown = generate_daily_review(store, day="2026-05-08", timezone="UTC")

        self.assertIn("No learning events are ready for review yet.", markdown)
        self.assertEqual(
            store.review_queries,
            [("2026-05-08T00:00:00+00:00", "2026-05-09T00:00:00+00:00")],
        )
        self.assertEqual(store.example_queries, [])

    def test_completion_marks_only_the_events_in_the_rendered_draft(self) -> None:
        store = ReviewStoreStub([PATTERN])
        draft = prepare_daily_review(store, day="2026-05-07", timezone="UTC")

        completion = complete_daily_review(store, draft, cooldown_days=3)

        self.assertEqual(completion.pattern_ids, (7,))
        self.assertEqual(completion.event_ids, (11, 12))
        self.assertEqual(store.reviewed, [(7, [11, 12])])
        self.assertEqual(len(store.cooldowns), 1)

    def test_practice_start_and_completion_use_an_explicit_session_id(self) -> None:
        store = PracticeStoreStub()
        first = start_practice(store, rounds=4)
        second = start_practice(store, rounds=4)

        self.assertEqual(first.session_id, 41)
        self.assertEqual(first.pattern_id, 7)
        self.assertIn("After practice", first.prompt)
        self.assertEqual(second.session_id, 42)

        completion = complete_practice(store, int(first.session_id), "good")

        self.assertEqual(completion.session_id, 41)
        self.assertEqual(completion.pattern_id, 7)
        self.assertEqual(store.completed, [(41, "good")])

    def test_practice_completion_rejects_an_unknown_session(self) -> None:
        store = PracticeStoreStub()

        with self.assertRaisesRegex(ValueError, "Practice session not found"):
            complete_practice(store, 999, "hard")
        self.assertEqual(store.completed, [])


if __name__ == "__main__":
    unittest.main()
