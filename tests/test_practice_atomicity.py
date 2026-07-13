from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import func, select

from engrain import db as db_module
from engrain.db import Store
from engrain.models import AnalysisSpec, InputRecord, LearningEvent
from engrain.orm import (
    AnalysisRunModel,
    ErrorPatternModel,
    LearningEventModel,
    LearningObservationModel,
    PracticeSessionModel,
    ReviewHistoryModel,
    ReviewStateModel,
)
from engrain.practice import complete_practice, start_practice
from engrain.review import complete_daily_review, prepare_daily_review
from engrain.sanitize import prepare_input


SPEC = AnalysisSpec(
    analyzer="local",
    analyzer_version="atomicity-test-v1",
    prompt_version="atomicity-test-v1",
    schema_version="atomicity-test-v1",
)


def ingest_content(store: Store, source_id: str = "practice") -> int:
    record = prepare_input(
        InputRecord(
            source_type="test",
            source_id=source_id,
            source_path=f"/home/private/{source_id}.jsonl",
            created_at="2026-07-10T08:00:00+00:00",
            session_id="session",
            text="I has a sufficiently clear English problem in my local environment.",
        )
    )
    assert record is not None
    return store.ingest_input(record).content_id


def learning_event(input_id: int, pattern_key: str, rule: str) -> LearningEvent:
    return LearningEvent(
        input_id=input_id,
        original_text="I has a problem.",
        natural_text="I have a problem.",
        issue_type="grammar",
        explanation="Use have with I.",
        reusable_rule=rule,
        similar_expressions=["I have a question."],
        practice_type="rewrite",
        severity=4,
        review_priority=4.5,
        output_markdown=True,
        output_anki=True,
        source_summary="test:session:source",
        pattern_key=pattern_key,
    )


def state_snapshot(store: Store, pattern_id: int) -> tuple[object, ...]:
    with store.session_factory() as session:
        state = session.scalar(
            select(ReviewStateModel).where(
                ReviewStateModel.object_type == "pattern",
                ReviewStateModel.object_id == pattern_id,
            )
        )
        assert state is not None
        return (
            state.due_at,
            state.stability,
            state.difficulty,
            state.fsrs_state,
            state.fsrs_step,
            state.last_reviewed_at,
            state.last_result,
            state.lapse_count,
        )


def practice_snapshot(store: Store, session_id: int) -> tuple[str | None, str | None]:
    with store.session_factory() as session:
        practice = session.get(PracticeSessionModel, session_id)
        assert practice is not None
        return practice.result, practice.completed_at


def review_history_count(store: Store, pattern_id: int) -> int:
    with store.session_factory() as session:
        return int(
            session.scalar(
                select(func.count())
                .select_from(ReviewHistoryModel)
                .where(
                    ReviewHistoryModel.object_type == "pattern",
                    ReviewHistoryModel.object_id == pattern_id,
                )
            )
            or 0
        )


class PracticeAtomicityTest(unittest.TestCase):
    def test_daily_review_completion_rolls_back_observations_and_fsrs_together(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                input_id = ingest_content(store, source_id="daily-rollback")
                store.add_learning_event(
                    learning_event(
                        input_id,
                        "test:daily-review-rollback",
                        "Use I have when writing in the first person.",
                    )
                )
                draft = prepare_daily_review(store)
                self.assertTrue(draft.items)
                pattern_id = draft.items[0].pattern_id
                before = state_snapshot(store, pattern_id)
                original_complete = db_module._complete_daily_review_in_session

                def fail_after_all_writes(*args: object, **kwargs: object) -> object:
                    completed = original_complete(*args, **kwargs)
                    session = args[0]
                    session.flush()  # type: ignore[union-attr]
                    raise RuntimeError("injected daily review failure")

                with patch(
                    "engrain.db._complete_daily_review_in_session",
                    side_effect=fail_after_all_writes,
                ):
                    with self.assertRaisesRegex(RuntimeError, "injected daily review failure"):
                        complete_daily_review(store, draft)

                with store.session_factory() as session:
                    observations = list(session.scalars(select(LearningObservationModel)))
                    pattern = session.get(ErrorPatternModel, draft.items[0].pattern_id)
                    event = session.scalar(select(LearningEventModel))
                    assert pattern is not None
                    assert event is not None
                    self.assertTrue(observations)
                    self.assertTrue(all(item.reviewed_at is None for item in observations))
                    self.assertIsNone(pattern.cooldown_until)
                    self.assertFalse(event.reviewed_in_daily)
                self.assertEqual(state_snapshot(store, pattern_id), before)
                self.assertEqual(review_history_count(store, pattern_id), 0)
            finally:
                store.close()

    def test_daily_review_completes_multiple_patterns_in_one_closed_set(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                input_id = ingest_content(store, source_id="daily-multiple")
                store.add_learning_event(
                    learning_event(input_id, "test:daily-first", "Use the first daily rule.")
                )
                store.add_learning_event(
                    learning_event(input_id, "test:daily-second", "Use the second daily rule.")
                )
                draft = prepare_daily_review(store, limit=3)
                self.assertEqual(len(draft.items), 2)

                completion = complete_daily_review(store, draft)

                self.assertCountEqual(completion.pattern_ids, draft.pattern_ids)
                self.assertEqual(len(completion.observation_ids), 2)
                with store.session_factory() as session:
                    observations = list(
                        session.scalars(
                            select(LearningObservationModel).order_by(
                                LearningObservationModel.id
                            )
                        )
                    )
                    patterns = list(
                        session.scalars(
                            select(ErrorPatternModel).order_by(ErrorPatternModel.id)
                        )
                    )
                    events = list(
                        session.scalars(
                            select(LearningEventModel).order_by(LearningEventModel.id)
                        )
                    )
                    self.assertTrue(all(value.reviewed_at is not None for value in observations))
                    self.assertEqual(len({value.reviewed_at for value in observations}), 1)
                    self.assertTrue(
                        all(value.cooldown_until is None for value in patterns)
                    )
                    self.assertTrue(all(value.reviewed_in_daily for value in events))
                    states = list(session.scalars(select(ReviewStateModel)))
                    self.assertTrue(all(value.last_result == "good" for value in states))
                    self.assertEqual(len(list(session.scalars(select(ReviewHistoryModel)))), 2)
                self.assertEqual(len(completion.next_due_by_pattern), 2)
            finally:
                store.close()

    def test_practice_completion_closes_session_schedule_and_history_together(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                input_id = ingest_content(store)
                store.add_learning_event(
                    learning_event(input_id, "test:practice-atomic", "Use I have, not I has.")
                )
                started = start_practice(store)
                assert started.session_id is not None
                assert started.pattern_id is not None
                before = state_snapshot(store, started.pattern_id)

                completion = complete_practice(store, started.session_id, "good")

                after = state_snapshot(store, started.pattern_id)
                result, completed_at = practice_snapshot(store, started.session_id)
                self.assertEqual(completion.pattern_id, started.pattern_id)
                self.assertEqual(result, "good")
                self.assertIsNotNone(completed_at)
                self.assertEqual(completed_at, after[5])
                self.assertEqual(after[6], "good")
                self.assertNotEqual(after[0], before[0])
                self.assertEqual(review_history_count(store, started.pattern_id), 1)

                # Repeating the same completion is idempotent and does not
                # advance the FSRS card or append a second history row.
                complete_practice(store, started.session_id, "good")
                self.assertEqual(state_snapshot(store, started.pattern_id), after)
                self.assertEqual(review_history_count(store, started.pattern_id), 1)

                with self.assertRaisesRegex(ValueError, "already completed"):
                    complete_practice(store, started.session_id, "hard")
                self.assertEqual(state_snapshot(store, started.pattern_id), after)
                self.assertEqual(review_history_count(store, started.pattern_id), 1)
            finally:
                store.close()

    def test_practice_completion_rolls_back_every_write_when_review_recording_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                input_id = ingest_content(store, source_id="rollback")
                store.add_learning_event(
                    learning_event(input_id, "test:practice-rollback", "Use I have in this sentence.")
                )
                started = start_practice(store)
                assert started.session_id is not None
                assert started.pattern_id is not None
                before = state_snapshot(store, started.pattern_id)
                original_record_review = db_module._record_review_in_session

                def fail_after_all_writes(*args: object, **kwargs: object) -> None:
                    original_record_review(*args, **kwargs)
                    session = args[0]
                    session.flush()  # type: ignore[union-attr]
                    raise RuntimeError("injected review history failure")

                with patch(
                    "engrain.db._record_review_in_session",
                    side_effect=fail_after_all_writes,
                ):
                    with self.assertRaisesRegex(RuntimeError, "injected review history failure"):
                        complete_practice(store, started.session_id, "again")

                self.assertEqual(practice_snapshot(store, started.session_id), (None, None))
                self.assertEqual(state_snapshot(store, started.pattern_id), before)
                self.assertEqual(review_history_count(store, started.pattern_id), 0)
            finally:
                store.close()

    def test_analysis_retry_refreshes_patterns_lost_when_old_run_events_are_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                input_id = ingest_content(store, source_id="analysis-retry")
                claim = store.claim_analysis(input_id, SPEC)
                old_event = learning_event(
                    input_id,
                    "test:old-analysis-pattern",
                    "Use the old analysis rule.",
                )
                store.complete_analysis(claim.run_id, input_id, [], [old_event])

                with store.session_factory.begin() as session:
                    run = session.get(AnalysisRunModel, claim.run_id)
                    assert run is not None
                    run.status = "failed"

                retried = store.claim_analysis(input_id, SPEC)
                new_event = learning_event(
                    input_id,
                    "test:new-analysis-pattern",
                    "Use the replacement analysis rule.",
                )
                store.complete_analysis(retried.run_id, input_id, [], [new_event])

                with store.session_factory() as session:
                    patterns = {
                        pattern.pattern_key: pattern
                        for pattern in session.scalars(select(ErrorPatternModel))
                    }
                    old_pattern = patterns["test:old-analysis-pattern"]
                    new_pattern = patterns["test:new-analysis-pattern"]
                    self.assertEqual(old_pattern.trigger_count, 0)
                    self.assertIsNone(old_pattern.example_event_id)
                    self.assertEqual(new_pattern.trigger_count, 1)
                    self.assertIsNotNone(new_pattern.example_event_id)
                    self.assertEqual(
                        [pattern.pattern_key for pattern in store.all_patterns()],
                        ["test:new-analysis-pattern"],
                    )
                    self.assertEqual(
                        int(
                            session.scalar(
                                select(func.count())
                                .select_from(LearningEventModel)
                                .where(LearningEventModel.pattern_key == "test:old-analysis-pattern")
                            )
                            or 0
                        ),
                        0,
                    )
                    self.assertEqual(
                        int(
                            session.scalar(
                                select(func.count())
                                .select_from(LearningObservationModel)
                                .where(LearningObservationModel.pattern_id == old_pattern.id)
                            )
                            or 0
                        ),
                        0,
                    )
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
