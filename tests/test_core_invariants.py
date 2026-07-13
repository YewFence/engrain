from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
import tempfile
import unittest

from engrain.analyze import analyze_input
from engrain.db import Store
from engrain.models import AnalysisSpec, CandidateIssue, InputRecord, LearningEvent
from engrain.orm import AnalysisRunModel
from engrain.precheck import Prechecker
from engrain.review import generate_daily_review
from engrain.sanitize import content_hash, legacy_content_hash, prepare_input
from engrain.scheduler import schedule_review
from engrain.weekly import weekly_stats


SPEC = AnalysisSpec(
    analyzer="local",
    analyzer_version="test-v1",
    prompt_version="test-v1",
    schema_version="test-v2",
)


def prepared_record(
    text: str,
    *,
    source_id: str,
    occurred_at: str = "2026-07-10T08:00:00+00:00",
) -> InputRecord:
    value = prepare_input(
        InputRecord(
            source_type="test",
            source_id=source_id,
            source_path=f"/home/private/sessions/{source_id}.jsonl",
            created_at=occurred_at,
            session_id="session",
            text=text,
        )
    )
    assert value is not None
    return value


def analyze_content(store: Store, input_id: int) -> None:
    row = store.get_input(input_id)
    assert row is not None
    issues = Prechecker().check(row.text, input_id)
    events = analyze_input(row, issues)
    claim = store.claim_analysis(input_id, SPEC)
    assert claim.should_execute
    store.complete_analysis(claim.run_id, input_id, issues, events)


class CoreInvariantTest(unittest.TestCase):
    def test_content_cache_preserves_case_sensitive_analysis_identity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                lowercase = store.ingest_input(
                    prepared_record(
                        "i have a sufficiently clear English problem.",
                        source_id="lowercase",
                    )
                )
                uppercase = store.ingest_input(
                    prepared_record(
                        "I have a sufficiently clear English problem.",
                        source_id="uppercase",
                    )
                )

                self.assertNotEqual(lowercase.content_id, uppercase.content_id)
                self.assertEqual(store.stats()["inputs"], 2)

                analyze_content(store, lowercase.content_id)
                analyze_content(store, uppercase.content_id)
                capitalization = [
                    pattern
                    for pattern in store.all_patterns()
                    if pattern.pattern_key == "engrain:en-capitalize-i"
                ]
                self.assertEqual(len(capitalization), 1)
                self.assertEqual(capitalization[0].trigger_count, 1)
            finally:
                store.close()

    def test_exact_legacy_content_hash_is_adopted_without_duplication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                text = "This is a sufficiently clear English sentence."
                legacy_record = prepared_record(text, source_id="legacy")
                legacy_record.content_hash = legacy_content_hash(text)
                legacy = store.ingest_input(legacy_record)

                current = store.ingest_input(
                    prepared_record(text, source_id="current")
                )

                self.assertEqual(current.content_id, legacy.content_id)
                self.assertFalse(current.content_created)
                self.assertEqual(store.stats()["inputs"], 1)
                row = store.get_input(legacy.content_id)
                assert row is not None
                self.assertEqual(row.content_hash, content_hash(text))
            finally:
                store.close()

    def test_legacy_uppercase_hash_does_not_capture_lowercase_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                uppercase_text = "This is a sufficiently clear English sentence."
                lowercase_text = uppercase_text.casefold()
                legacy_record = prepared_record(uppercase_text, source_id="legacy-uppercase")
                legacy_record.content_hash = legacy_content_hash(uppercase_text)
                uppercase = store.ingest_input(legacy_record)

                lowercase = store.ingest_input(
                    prepared_record(lowercase_text, source_id="current-lowercase")
                )

                self.assertNotEqual(lowercase.content_id, uppercase.content_id)
                self.assertEqual(store.stats()["inputs"], 2)
                uppercase_row = store.get_input(uppercase.content_id)
                lowercase_row = store.get_input(lowercase.content_id)
                assert uppercase_row is not None
                assert lowercase_row is not None
                self.assertEqual(uppercase_row.content_hash, content_hash(uppercase_text))
                self.assertEqual(lowercase_row.content_hash, content_hash(lowercase_text))
            finally:
                store.close()

    def test_content_is_cached_but_each_real_occurrence_is_counted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                first = store.ingest_input(
                    prepared_record("i has a problem in my local.", source_id="one")
                )
                analyze_content(store, first.content_id)
                second = store.ingest_input(
                    prepared_record("i has a problem in my local.", source_id="two")
                )

                self.assertEqual(first.content_id, second.content_id)
                self.assertTrue(second.occurrence_created)
                self.assertFalse(second.content_created)
                stats = store.stats()
                self.assertEqual(stats["inputs"], 1)
                self.assertEqual(stats["source_occurrences"], 2)
                self.assertEqual(stats["learning_events"], 3)
                self.assertEqual(stats["learning_observations"], 6)
                self.assertTrue(all(pattern.trigger_count == 2 for pattern in store.all_patterns()))
                self.assertTrue(
                    all(
                        len(store.review_examples_for_pattern(int(pattern.id), limit=2)) == 1
                        for pattern in store.all_patterns()
                    )
                )

                exact_retry = store.ingest_input(
                    prepared_record("i has a problem in my local.", source_id="two")
                )
                self.assertFalse(exact_retry.occurrence_created)
                self.assertEqual(store.stats()["source_occurrences"], 2)
            finally:
                store.close()

    def test_same_source_with_changed_content_is_a_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                store.ingest_input(prepared_record("i has a problem in my local.", source_id="same"))
                with self.assertRaisesRegex(ValueError, "changed content"):
                    store.ingest_input(
                        prepared_record("i has another problem in my local.", source_id="same")
                    )
            finally:
                store.close()

    def test_moving_a_log_does_not_create_a_second_source_occurrence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                original = prepared_record(
                    "This is a sufficiently clear English sentence.",
                    source_id="stable-message",
                )
                first = store.ingest_input(original)
                moved = replace(
                    prepared_record(
                        "This is a sufficiently clear English sentence.",
                        source_id="stable-message",
                    ),
                    source_path="/a/different/archive/session.jsonl",
                )

                repeated = store.ingest_input(moved)

                self.assertEqual(repeated.content_id, first.content_id)
                self.assertEqual(repeated.occurrence_id, first.occurrence_id)
                self.assertFalse(repeated.occurrence_created)
                self.assertEqual(store.stats()["source_occurrences"], 1)
            finally:
                store.close()

    def test_historical_occurrence_keeps_activity_date_but_enters_due_review_queue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                ingest = store.ingest_input(
                    prepared_record(
                        "i has a historical problem in my local.",
                        source_id="old",
                        occurred_at="2026-04-30T12:00:00+00:00",
                    )
                )
                analyze_content(store, ingest.content_id)

                self.assertIn("I have", generate_daily_review(store))
                self.assertIn(
                    "No error patterns are due for review yet.",
                    generate_daily_review(store, day="2026-04-30"),
                )
                stats = weekly_stats(store, week="2026-04-30")
                self.assertGreater(stats["totals"]["event_count"], 0)
                self.assertEqual(stats["totals"]["occurrence_count"], 1)
            finally:
                store.close()

    def test_pattern_identity_uses_pattern_key_not_display_wording(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                first = store.ingest_input(
                    prepared_record("This sentence has enough English words.", source_id="a")
                )
                second = store.ingest_input(
                    prepared_record("Another sentence has enough English words.", source_id="b")
                )
                store.add_learning_event(
                    make_event(first.content_id, "stable:article-use", "Use an article before this noun.")
                )
                store.add_learning_event(
                    make_event(second.content_id, "stable:article-use", "Add a or the before the noun.")
                )
                patterns = store.all_patterns()
                self.assertEqual(len(patterns), 1)
                self.assertEqual(patterns[0].trigger_count, 2)

                third = store.ingest_input(
                    prepared_record("A third sentence has enough English words.", source_id="c")
                )
                store.add_learning_event(
                    make_event(third.content_id, "stable:different-concept", "Add a or the before the noun.")
                )
                self.assertEqual(len(store.all_patterns()), 2)
            finally:
                store.close()

    def test_local_analysis_deduplicates_by_pattern_key_not_display_wording(self) -> None:
        row = {
            "id": 9,
            "source_type": "test",
            "source_id": "message",
            "source_path": "/private/session.jsonl",
            "session_id": "session",
            "text": "This sentence contains enough English words for analysis.",
        }
        issues = [
            CandidateIssue(
                input_id=9,
                rule_id=rule_id,
                category="grammar",
                message="The same fallback display wording.",
                offset=0,
                length=4,
                replacements=[replacement],
                confidence=0.8,
            )
            for rule_id, replacement in (
                ("UNKNOWN_RULE_ONE", "That"),
                ("UNKNOWN_RULE_TWO", "A"),
            )
        ]

        events = analyze_input(row, issues)

        self.assertEqual(
            [event.pattern_key for event in events],
            ["engrain:unknown-rule-one", "engrain:unknown-rule-two"],
        )

    def test_analysis_commit_is_atomic_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                ingest = store.ingest_input(
                    prepared_record("i has an atomic problem in my local.", source_id="atomic")
                )
                row = store.get_input(ingest.content_id)
                assert row is not None
                issues = Prechecker().check(row.text, ingest.content_id)
                valid_events = analyze_input(row, issues)
                invalid = replace(valid_events[0], input_id=ingest.content_id + 999)
                claim = store.claim_analysis(ingest.content_id, SPEC)

                with self.assertRaisesRegex(ValueError, "different input"):
                    store.complete_analysis(
                        claim.run_id,
                        ingest.content_id,
                        issues,
                        [valid_events[0], invalid],
                    )
                self.assertEqual(store.stats()["candidate_issues"], 0)
                self.assertEqual(store.stats()["learning_events"], 0)
                self.assertEqual(store.stats()["error_patterns"], 0)

                store.fail_analysis(claim.run_id, "injected failure")
                retried = store.claim_analysis(ingest.content_id, SPEC)
                self.assertEqual(retried.run_id, claim.run_id)
                committed = store.complete_analysis(
                    retried.run_id,
                    ingest.content_id,
                    issues,
                    valid_events,
                )
                repeated = store.complete_analysis(
                    retried.run_id,
                    ingest.content_id,
                    issues,
                    valid_events,
                )
                self.assertEqual(repeated, committed)
                self.assertEqual(store.stats()["learning_events"], len(valid_events))
                run = store.session.get(AnalysisRunModel, claim.run_id)
                assert run is not None
                self.assertEqual(run.attempt_count, 2)
                self.assertEqual(run.status, "succeeded")
            finally:
                store.close()

    def test_fsrs_schedule_does_not_use_pattern_priority_as_stability(self) -> None:
        now = datetime(2026, 7, 10, 12, tzinfo=UTC)
        base = {
            "id": 1,
            "object_id": 1,
            "stability": 0.0,
            "difficulty": 0.0,
            "due_at": now.isoformat(),
            "last_reviewed_at": None,
            "fsrs_state": 1,
            "fsrs_step": None,
        }
        low = schedule_review({**base, "priority": 1.0}, "good", now=now)
        high = schedule_review({**base, "priority": 5.0}, "good", now=now)
        self.assertEqual(low, high)
        self.assertEqual(low.fsrs_state, 1)
        self.assertEqual(low.fsrs_step, 1)


def make_event(input_id: int, pattern_key: str, rule: str) -> LearningEvent:
    return LearningEvent(
        input_id=input_id,
        original_text="This sentence has enough English words.",
        natural_text="This sentence has enough English words.",
        issue_type="grammar",
        explanation="A reusable explanation.",
        reusable_rule=rule,
        similar_expressions=[],
        practice_type="rewrite",
        severity=3,
        review_priority=3.0,
        output_markdown=True,
        output_anki=False,
        source_summary="test#0123456789abcdef",
        pattern_key=pattern_key,
    )


if __name__ == "__main__":
    unittest.main()
