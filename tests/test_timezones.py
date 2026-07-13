from __future__ import annotations

from datetime import UTC, date, datetime
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sqlalchemy import select

from engrain.db import Store
from engrain.exporters import export_daily_review, export_weekly_review
from engrain.models import InputRecord, LearningEvent
from engrain.orm import LearningObservationModel, ReviewHistoryModel, ReviewStateModel
from engrain.review import DailyReviewDraft, prepare_daily_review
from engrain.time_utils import detect_system_timezone_name, local_day_utc_range
from engrain.weekly import render_weekly_review_template, week_window, weekly_stats


SHANGHAI = "Asia/Shanghai"
PATTERN_KEY = "test:timezone-boundary"


class TimezoneBoundaryTest(unittest.TestCase):
    def test_system_timezone_detection_uses_iana_name_and_falls_back_to_utc(self) -> None:
        with patch.dict(os.environ, {"TZ": SHANGHAI}, clear=True):
            self.assertEqual(detect_system_timezone_name(), SHANGHAI)

        with (
            patch.dict(os.environ, {}, clear=True),
            patch("engrain.time_utils._timezone_name_from_localtime", return_value=""),
            patch("engrain.time_utils._timezone_name_from_etc_timezone", return_value=""),
            patch("engrain.time_utils._timezone_name_from_runtime", return_value=""),
        ):
            self.assertEqual(detect_system_timezone_name(), "UTC")

    def test_daily_review_converts_local_day_end_to_fsrs_due_cutoff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "profile.sqlite3")
            store.init()
            try:
                for source_id, occurred_at, text in (
                    ("before", "2026-07-09T15:59:59Z", "Before the local day boundary."),
                    ("first", "2026-07-09T16:30:00Z", "First local-day example sentence."),
                    ("last", "2026-07-10T15:59:59Z", "Last local-day example sentence."),
                    ("next", "2026-07-10T16:00:00Z", "At the next local day boundary."),
                ):
                    add_analyzed_occurrence(store, source_id, occurred_at, text)
                with store.session_factory.begin() as session:
                    state = session.scalar(
                        select(ReviewStateModel).where(ReviewStateModel.object_type == "pattern")
                    )
                    assert state is not None
                    state.due_at = "2026-07-10T16:00:00+00:00"

                shanghai_draft = prepare_daily_review(
                    store,
                    day="2026-07-10",
                    timezone=SHANGHAI,
                )
                self.assertEqual(observation_times(store, shanghai_draft), set())
                self.assertIn("# Daily Review 2026-07-10", shanghai_draft.markdown)

                next_day = prepare_daily_review(
                    store,
                    day="2026-07-11",
                    timezone=SHANGHAI,
                )
                self.assertEqual(
                    observation_times(store, next_day),
                    {
                        "2026-07-09T15:59:59Z",
                        "2026-07-09T16:30:00Z",
                        "2026-07-10T15:59:59Z",
                        "2026-07-10T16:00:00Z",
                    },
                )

                utc_draft = prepare_daily_review(
                    store,
                    day="2026-07-10",
                    timezone="UTC",
                )
                self.assertEqual(
                    observation_times(store, utc_draft),
                    {
                        "2026-07-09T15:59:59Z",
                        "2026-07-09T16:30:00Z",
                        "2026-07-10T15:59:59Z",
                        "2026-07-10T16:00:00Z",
                    },
                )

                export_path = export_daily_review(
                    store,
                    Path(tmp) / "exports",
                    day="2026-07-10",
                    timezone=SHANGHAI,
                )
                self.assertEqual(export_path.name, "daily-review-2026-07-10.md")
                self.assertIn("# Daily Review 2026-07-10", export_path.read_text(encoding="utf-8"))
            finally:
                store.close()

    def test_shanghai_week_boundaries_apply_to_activity_and_review_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "profile.sqlite3")
            store.init()
            try:
                for source_id, occurred_at, text in (
                    ("previous", "2026-07-05T15:59:59Z", "Before current week words."),
                    ("monday", "2026-07-05T16:30:00Z", "One two three four five."),
                    ("sunday", "2026-07-12T15:59:59Z", "Six seven eight nine ten eleven."),
                    ("following", "2026-07-12T16:00:00Z", "After current week words."),
                ):
                    add_analyzed_occurrence(store, source_id, occurred_at, text)

                add_pending_occurrence(
                    store,
                    "pending",
                    "2026-07-08T08:00:00Z",
                    "These pending words must never affect the denominator.",
                )
                pattern_id = int(store.all_patterns(limit=1)[0].id)
                with store.session_factory.begin() as session:
                    for result, reviewed_at in (
                        ("again", "2026-07-05T15:59:59Z"),
                        ("hard", "2026-07-05T16:30:00Z"),
                        ("good", "2026-07-12T15:59:59Z"),
                        ("easy", "2026-07-12T16:00:00Z"),
                    ):
                        session.add(
                            ReviewHistoryModel(
                                object_type="pattern",
                                object_id=pattern_id,
                                result=result,
                                reviewed_at=reviewed_at,
                                next_due="2026-08-01T00:00:00+00:00",
                            )
                        )

                stats = weekly_stats(
                    store,
                    week="2026-07-10",
                    timezone=SHANGHAI,
                )

                self.assertEqual(
                    stats["week"],
                    {
                        "start": "2026-07-06",
                        "end": "2026-07-13",
                        "previous_start": "2026-06-29",
                        "previous_end": "2026-07-06",
                        "timezone": SHANGHAI,
                    },
                )
                self.assertEqual(stats["totals"]["event_count"], 2)
                self.assertEqual(stats["totals"]["occurrence_count"], 2)
                self.assertEqual(stats["totals"]["word_count"], 11)
                self.assertEqual(stats["totals"]["review_count"], 2)
                self.assertEqual(stats["totals"]["struggle_review_count"], 1)
                self.assertEqual(stats["review_struggles"][0]["hard"], 1)
                self.assertEqual(stats["review_struggles"][0]["again"], 0)

                markdown = render_weekly_review_template(stats)
                self.assertIn("# Weekly Review 2026-07-06 to 2026-07-12", markdown)
                self.assertNotIn("# Weekly Review 2026-07-06 to 2026-07-13", markdown)

                export_path = export_weekly_review(
                    store,
                    Path(tmp) / "exports",
                    week="2026-07-10",
                    timezone=SHANGHAI,
                )
                self.assertEqual(export_path.name, "weekly-review-2026-07-06.md")
                self.assertIn(
                    "# Weekly Review 2026-07-06 to 2026-07-12",
                    export_path.read_text(encoding="utf-8"),
                )
            finally:
                store.close()

    def test_default_week_date_and_utc_compatibility_use_requested_timezone(self) -> None:
        moment = datetime(2026, 7, 5, 16, 30, tzinfo=UTC)

        shanghai = week_window(timezone=SHANGHAI, now=moment)
        utc = week_window(timezone="UTC", now=moment)
        shanghai_day = local_day_utc_range(date(2026, 7, 10), SHANGHAI)
        utc_day = local_day_utc_range(date(2026, 7, 10), "UTC")

        self.assertEqual(shanghai.start.isoformat(), "2026-07-06")
        self.assertEqual(shanghai.start_at, "2026-07-05T16:00:00+00:00")
        self.assertEqual(shanghai.end_at, "2026-07-12T16:00:00+00:00")
        self.assertEqual(utc.start.isoformat(), "2026-06-29")
        self.assertEqual(utc.start_at, "2026-06-29T00:00:00+00:00")
        self.assertEqual(utc.end_at, "2026-07-06T00:00:00+00:00")
        self.assertEqual(shanghai_day.start, "2026-07-09T16:00:00+00:00")
        self.assertEqual(shanghai_day.end, "2026-07-10T16:00:00+00:00")
        self.assertEqual(utc_day.start, "2026-07-10T00:00:00+00:00")
        self.assertEqual(utc_day.end, "2026-07-11T00:00:00+00:00")


def add_analyzed_occurrence(
    store: Store,
    source_id: str,
    occurred_at: str,
    text: str,
) -> int:
    input_id = add_pending_occurrence(store, source_id, occurred_at, text)
    store.add_learning_event(
        LearningEvent(
            input_id=input_id,
            original_text=text,
            natural_text=text,
            issue_type="grammar",
            explanation="Timezone boundary test event.",
            reusable_rule="Keep local reporting boundaries stable.",
            similar_expressions=[],
            practice_type="rewrite",
            severity=3,
            review_priority=3.5,
            output_markdown=True,
            output_anki=False,
            source_summary=f"test:session:{source_id}",
            pattern_key=PATTERN_KEY,
        )
    )
    store.mark_input_analyzed(input_id)
    return input_id


def add_pending_occurrence(
    store: Store,
    source_id: str,
    occurred_at: str,
    text: str,
) -> int:
    result = store.ingest_input(
        InputRecord(
            source_type="test",
            source_id=source_id,
            source_path=f"/tmp/{source_id}.jsonl",
            created_at=occurred_at,
            session_id="timezone-tests",
            text=text,
            content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        )
    )
    return result.content_id


def observation_times(store: Store, draft: DailyReviewDraft) -> set[str]:
    observation_ids = {
        observation_id
        for item in draft.items
        for observation_id in item.observation_ids
    }
    if not observation_ids:
        return set()
    with store.session_factory() as session:
        return {
            str(value)
            for value in session.scalars(
                select(LearningObservationModel.occurred_at).where(
                    LearningObservationModel.id.in_(observation_ids)
                )
            )
        }


if __name__ == "__main__":
    unittest.main()
