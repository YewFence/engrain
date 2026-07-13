from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from engrain.db import DailyReviewCommitResult, DailyReviewScheduleResult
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
    "due_at": "2026-05-07T12:00:00+00:00",
}

EVENT = {
    "original_text": "Can you help me to fix this?",
    "natural_text": "Can you help me fix this?",
    "source_summary": "codex:session:message",
}


class ReviewStoreStub:
    def __init__(self, patterns: list[dict[str, Any]]) -> None:
        self.patterns = patterns
        self.review_queries: list[str] = []
        self.example_queries: list[tuple[int, int]] = []
        self.reviewed: list[tuple[int, list[int]]] = []
        self.scheduled: list[tuple[int, str]] = []

    def top_patterns_for_review(
        self,
        due_before: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        self.review_queries.append(due_before)
        return [pattern for pattern in self.patterns if pattern["due_at"] <= due_before][:limit]

    def review_examples_for_pattern(
        self,
        pattern_id: int,
        limit: int,
    ) -> list[dict[str, str]]:
        self.example_queries.append((pattern_id, limit))
        return [EVENT]

    def mark_pattern_events_reviewed(
        self,
        pattern_id: int,
        *,
        observation_ids: list[int],
    ) -> None:
        self.reviewed.append((pattern_id, observation_ids))

    def complete_daily_review(
        self,
        items: Any,
        result: str,
    ) -> DailyReviewCommitResult:
        completed: list[int] = []
        schedules: list[DailyReviewScheduleResult] = []
        for pattern_id, observation_ids in items:
            selected = list(observation_ids)
            self.reviewed.append((pattern_id, selected))
            self.scheduled.append((pattern_id, result))
            completed.extend(selected)
            schedules.append(
                DailyReviewScheduleResult(
                    pattern_id=pattern_id,
                    result=result,
                    next_due="2026-05-08T12:00:00+00:00",
                )
            )
        return DailyReviewCommitResult(tuple(completed), tuple(schedules))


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
        self.assertEqual(
            store.example_queries,
            [(7, 2)],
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

    def test_review_date_excludes_patterns_not_due_by_that_day(self) -> None:
        store = ReviewStoreStub([PATTERN])

        markdown = generate_daily_review(store, day="2026-05-06", timezone="UTC")

        self.assertIn("No error patterns are due for review yet.", markdown)
        self.assertEqual(
            store.review_queries,
            ["2026-05-06T23:59:59.999999+00:00"],
        )
        self.assertEqual(store.example_queries, [])

    def test_completion_marks_only_the_events_in_the_rendered_draft(self) -> None:
        store = ReviewStoreStub([PATTERN])
        draft = prepare_daily_review(store, day="2026-05-07", timezone="UTC")

        completion = complete_daily_review(store, draft, result="hard")

        self.assertEqual(completion.pattern_ids, (7,))
        self.assertEqual(completion.event_ids, (11, 12))
        self.assertEqual(store.reviewed, [(7, [11, 12])])
        self.assertEqual(store.scheduled, [(7, "hard")])
        self.assertEqual(completion.next_due_by_pattern, ((7, "2026-05-08T12:00:00+00:00"),))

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
