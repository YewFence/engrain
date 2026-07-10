from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import unittest

from alembic import command

from engrain.db import alembic_config


REVISION_0001 = "0001_initial_schema"
REVISION_0002 = "0002_occurrences_analysis"


class MigrationTest(unittest.TestCase):
    def test_empty_database_upgrades_to_head(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "empty.sqlite3"

            command.upgrade(alembic_config(db_path), "head")

            with sqlite3.connect(db_path) as connection:
                self.assertEqual(alembic_revision(connection), REVISION_0002)
                self.assertTrue(
                    {
                        "inputs",
                        "source_occurrences",
                        "analysis_runs",
                        "learning_observations",
                    }.issubset(table_names(connection))
                )
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_populated_0001_round_trip_preserves_legacy_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "populated.sqlite3"
            config = alembic_config(db_path)
            command.upgrade(config, REVISION_0001)
            populate_0001(db_path)

            command.upgrade(config, "head")

            with sqlite3.connect(db_path) as connection:
                connection.row_factory = sqlite3.Row
                self.assertEqual(alembic_revision(connection), REVISION_0002)
                self.assert_upgraded_legacy_data(connection)

            command.downgrade(config, REVISION_0001)

            with sqlite3.connect(db_path) as connection:
                connection.row_factory = sqlite3.Row
                self.assertEqual(alembic_revision(connection), REVISION_0001)
                self.assert_downgraded_legacy_data(connection)

    def assert_upgraded_legacy_data(self, connection: sqlite3.Connection) -> None:
        occurrences = connection.execute(
            "SELECT * FROM source_occurrences ORDER BY input_id"
        ).fetchall()
        self.assertEqual(len(occurrences), 2)
        self.assertEqual([row["input_id"] for row in occurrences], [1, 2])
        self.assertEqual(occurrences[0]["occurred_at"], "2026-05-01T10:00:00+00:00")
        self.assertEqual(occurrences[1]["occurred_at"], "2026-05-02T11:00:00+00:00")
        self.assertIsNotNone(occurrences[0]["analyzed_at"])
        self.assertIsNone(occurrences[1]["analyzed_at"])
        for occurrence in occurrences:
            self.assertRegex(occurrence["source_key"], r"^[0-9a-f]{64}$")
            self.assertRegex(
                occurrence["public_source_summary"],
                r"^[a-z0-9._-]+#[0-9a-f]{16}$",
            )

        runs = connection.execute("SELECT * FROM analysis_runs ORDER BY input_id").fetchall()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["input_id"], 1)
        self.assertEqual(runs[0]["run_key"], "legacy-0001")
        self.assertEqual(runs[0]["status"], "succeeded")
        self.assertEqual(runs[0]["attempt_count"], 1)
        self.assertEqual(json.loads(runs[0]["result_json"])["candidate_count"], 1)
        self.assertEqual(json.loads(runs[0]["result_json"])["event_count"], 1)

        candidate = connection.execute(
            "SELECT analysis_run_id FROM candidate_issues WHERE id = 31"
        ).fetchone()
        event = connection.execute(
            "SELECT analysis_run_id, pattern_key, analyzed_at "
            "FROM learning_events WHERE id = 21"
        ).fetchone()
        self.assertEqual(candidate["analysis_run_id"], runs[0]["id"])
        self.assertEqual(event["analysis_run_id"], runs[0]["id"])
        self.assertEqual(event["analyzed_at"], "2026-05-04T08:00:00+00:00")

        expected_pattern_key = "legacy:" + hashlib.sha256(
            b"grammar::use has with third-person singular subjects"
        ).hexdigest()
        pattern = connection.execute(
            "SELECT pattern_key, trigger_count, last_triggered_at "
            "FROM error_patterns WHERE id = 11"
        ).fetchone()
        self.assertEqual(pattern["pattern_key"], expected_pattern_key)
        self.assertEqual(event["pattern_key"], expected_pattern_key)
        self.assertEqual(pattern["trigger_count"], 1)
        self.assertEqual(pattern["last_triggered_at"], "2026-05-01T10:00:00+00:00")

        observation = connection.execute(
            "SELECT * FROM learning_observations WHERE learning_event_id = 21"
        ).fetchone()
        self.assertIsNotNone(observation)
        self.assertEqual(observation["occurrence_id"], occurrences[0]["id"])
        self.assertEqual(observation["pattern_id"], 11)
        self.assertEqual(observation["occurred_at"], "2026-05-01T10:00:00+00:00")
        self.assertEqual(observation["reviewed_at"], "2026-05-04T08:00:00+00:00")

        review_state = connection.execute(
            "SELECT * FROM review_states WHERE id = 41"
        ).fetchone()
        self.assertEqual(review_state["scheduler_name"], "fsrs-6")
        self.assertEqual(review_state["fsrs_state"], 1)
        self.assertIsNone(review_state["fsrs_step"])
        self.assertEqual(review_state["stability"], 2.5)
        self.assertEqual(review_state["difficulty"], 4.0)

        completed = connection.execute(
            "SELECT result, created_at, completed_at FROM practice_sessions WHERE id = 61"
        ).fetchone()
        pending = connection.execute(
            "SELECT result, completed_at FROM practice_sessions WHERE id = 62"
        ).fetchone()
        self.assertEqual(completed["result"], "good")
        self.assertEqual(completed["completed_at"], completed["created_at"])
        self.assertIsNone(pending["result"])
        self.assertIsNone(pending["completed_at"])

        self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def assert_downgraded_legacy_data(self, connection: sqlite3.Connection) -> None:
        tables = table_names(connection)
        self.assertFalse(
            {"source_occurrences", "analysis_runs", "learning_observations"} & tables
        )

        self.assertNotIn("analysis_run_id", column_names(connection, "candidate_issues"))
        self.assertNotIn("pattern_key", column_names(connection, "error_patterns"))
        self.assertTrue(
            {"analysis_run_id", "pattern_key", "analyzed_at"}.isdisjoint(
                column_names(connection, "learning_events")
            )
        )
        self.assertTrue(
            {"scheduler_name", "fsrs_state", "fsrs_step"}.isdisjoint(
                column_names(connection, "review_states")
            )
        )
        self.assertNotIn("completed_at", column_names(connection, "practice_sessions"))

        expected_counts = {
            "inputs": 2,
            "candidate_issues": 1,
            "error_patterns": 1,
            "learning_events": 1,
            "review_states": 1,
            "review_history": 1,
            "practice_sessions": 2,
        }
        for table, expected in expected_counts.items():
            with self.subTest(table=table):
                actual = connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                self.assertEqual(actual, expected)

        input_row = connection.execute(
            "SELECT text, analyzed FROM inputs WHERE id = 1"
        ).fetchone()
        event = connection.execute(
            "SELECT input_id, pattern_id, original_text, natural_text "
            "FROM learning_events WHERE id = 21"
        ).fetchone()
        review_state = connection.execute(
            "SELECT stability, difficulty, due_at, last_result "
            "FROM review_states WHERE id = 41"
        ).fetchone()
        practice_results = connection.execute(
            "SELECT id, result FROM practice_sessions ORDER BY id"
        ).fetchall()

        self.assertEqual(input_row["text"], "i has a problem in my local.")
        self.assertEqual(input_row["analyzed"], 1)
        self.assertEqual(event["input_id"], 1)
        self.assertEqual(event["pattern_id"], 11)
        self.assertEqual(event["original_text"], "i has a problem in my local.")
        self.assertEqual(event["natural_text"], "I have a problem locally.")
        self.assertEqual(review_state["stability"], 2.5)
        self.assertEqual(review_state["difficulty"], 4.0)
        self.assertEqual(review_state["last_result"], "hard")
        self.assertEqual(
            [(row["id"], row["result"]) for row in practice_results],
            [(61, "good"), (62, None)],
        )
        self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


def populate_0001(db_path: Path) -> None:
    with sqlite3.connect(db_path) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executemany(
            """
            INSERT INTO inputs (
                id, source_type, source_id, source_path, created_at, session_id,
                text, context_tags, desensitized, analyzed, content_hash, metadata,
                inserted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1,
                    "codex",
                    "message-1",
                    "/home/yewfence/private/session.jsonl",
                    "2026-05-01T10:00:00+00:00",
                    "session-secret-1",
                    "i has a problem in my local.",
                    '["legacy"]',
                    1,
                    1,
                    hashlib.sha256(b"legacy-analyzed").hexdigest(),
                    '{"workspace":"private"}',
                    "2026-05-03T12:00:00+00:00",
                ),
                (
                    2,
                    "claude-code",
                    "message-2",
                    "/tmp/legacy-session.jsonl",
                    "2026-05-02T11:00:00+00:00",
                    "session-secret-2",
                    "This input has not been analyzed yet.",
                    "[]",
                    0,
                    0,
                    hashlib.sha256(b"legacy-pending").hexdigest(),
                    "{}",
                    "2026-05-03T13:00:00+00:00",
                ),
            ],
        )
        connection.execute(
            """
            INSERT INTO candidate_issues (
                id, input_id, rule_id, category, message, offset, length,
                replacements, confidence, raw_payload, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                31,
                1,
                "engrain-subject-verb",
                "grammar",
                "Use have with I.",
                2,
                3,
                '["have"]',
                0.99,
                "{}",
                "2026-05-04T07:59:00+00:00",
            ),
        )
        connection.execute(
            """
            INSERT INTO error_patterns (
                id, signature, title, issue_type, reusable_rule, severity,
                priority, trigger_count, example_event_id, last_triggered_at,
                cooldown_until, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                11,
                "grammar::use has with third-person singular subjects",
                "Subject-verb agreement",
                "grammar",
                "Use has with third-person singular subjects",
                4,
                4.5,
                99,
                None,
                "2026-04-01T00:00:00+00:00",
                None,
                "2026-04-01T00:00:00+00:00",
                "2026-05-04T08:00:00+00:00",
            ),
        )
        connection.execute(
            """
            INSERT INTO learning_events (
                id, input_id, pattern_id, original_text, natural_text,
                issue_type, explanation, reusable_rule, similar_expressions,
                practice_type, severity, review_priority, output_markdown,
                output_anki, user_confirmed, reviewed_in_daily, ignored,
                source_summary, generated_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                21,
                1,
                11,
                "i has a problem in my local.",
                "I have a problem locally.",
                "grammar",
                "I takes have, not has.",
                "Use have with I and has with third-person singular subjects.",
                '["I have a problem."]',
                "rewrite",
                4,
                4.5,
                1,
                0,
                1,
                1,
                0,
                "codex:session-secret-1:message-1@/home/yewfence/private/session.jsonl",
                "local",
                "2026-05-04T08:00:00+00:00",
            ),
        )
        connection.execute(
            "UPDATE error_patterns SET example_event_id = 21 WHERE id = 11"
        )
        connection.execute(
            """
            INSERT INTO review_states (
                id, object_type, object_id, stability, difficulty, due_at,
                last_reviewed_at, last_result, lapse_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                41,
                "pattern",
                11,
                2.5,
                4.0,
                "2026-05-10T00:00:00+00:00",
                "2026-05-03T00:00:00+00:00",
                "hard",
                2,
            ),
        )
        connection.execute(
            """
            INSERT INTO review_history (
                id, object_type, object_id, result, reviewed_at, next_due
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                51,
                "pattern",
                11,
                "hard",
                "2026-05-03T00:00:00+00:00",
                "2026-05-10T00:00:00+00:00",
            ),
        )
        connection.executemany(
            """
            INSERT INTO practice_sessions (
                id, pattern_id, prompt, rounds, result, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    61,
                    11,
                    "Completed legacy practice",
                    4,
                    "good",
                    "2026-05-05T09:00:00+00:00",
                ),
                (
                    62,
                    11,
                    "Pending legacy practice",
                    3,
                    None,
                    "2026-05-06T09:00:00+00:00",
                ),
            ],
        )


def alembic_revision(connection: sqlite3.Connection) -> str:
    row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    if row is None:
        raise AssertionError("alembic_version has no revision")
    return str(row[0])


def table_names(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }


def column_names(connection: sqlite3.Connection, table: str) -> set[str]:
    if not re.fullmatch(r"[a-z_]+", table):
        raise ValueError(f"Unsafe table name: {table!r}")
    return {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}


if __name__ == "__main__":
    unittest.main()
