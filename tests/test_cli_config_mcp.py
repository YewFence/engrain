from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from engrain.cli import LOGGER, analysis_heartbeat, main
from engrain.config import AppConfig, default_data_home
from engrain.mcp_contract import contract


SAMPLE_TEXT = "i has a problem and it works in my local."


class ConfigTest(unittest.TestCase):
    def test_xdg_data_home_controls_default_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["XDG_DATA_HOME"] = tmp
            env.pop("ENGRAIN_DB", None)
            env.pop("ENGRAIN_EXPORT_DIR", None)
            env.pop("ENGRAIN_ANALYZER", None)
            env.pop("ENGRAIN_TIMEZONE", None)
            completed = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    (
                        "import json; "
                        "from engrain.config import AppConfig; "
                        "config = AppConfig.from_args(); "
                        "print(json.dumps({"
                        "'db_path': str(config.db_path), "
                        "'export_dir': str(config.export_dir)"
                        "}))"
                    ),
                ],
                check=True,
                capture_output=True,
                env=env,
                text=True,
            )

            payload = json.loads(completed.stdout)
            expected_home = Path(tmp) / "engrain"
            self.assertEqual(Path(payload["db_path"]), expected_home / "engrain.sqlite3")
            self.assertEqual(Path(payload["export_dir"]), expected_home / "exports")

    def test_empty_xdg_data_home_falls_back_to_user_data_directory(self) -> None:
        env = os.environ.copy()
        env["XDG_DATA_HOME"] = ""
        env.pop("ENGRAIN_DB", None)
        env.pop("ENGRAIN_EXPORT_DIR", None)
        env.pop("ENGRAIN_ANALYZER", None)
        env.pop("ENGRAIN_TIMEZONE", None)
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import json; "
                    "from engrain.config import AppConfig; "
                    "config = AppConfig.from_args(); "
                    "print(json.dumps({"
                    "'db_path': str(config.db_path), "
                    "'export_dir': str(config.export_dir)"
                    "}))"
                ),
            ],
            check=True,
            capture_output=True,
            env=env,
            text=True,
        )

        payload = json.loads(completed.stdout)
        expected_home = Path.home() / ".local" / "share" / "engrain"
        self.assertEqual(Path(payload["db_path"]), expected_home / "engrain.sqlite3")
        self.assertEqual(Path(payload["export_dir"]), expected_home / "exports")

    def test_relative_xdg_data_home_is_ignored(self) -> None:
        with patch.dict(os.environ, {"XDG_DATA_HOME": "relative/data"}, clear=True):
            resolved = default_data_home()

        self.assertEqual(resolved, Path.home() / ".local" / "share")

    def test_openai_model_alone_does_not_enable_openai_analyzer(self) -> None:
        with patch.dict(os.environ, {"OPENAI_MODEL": "example-model"}, clear=True):
            config = AppConfig.from_args()

        self.assertEqual(config.analyzer, "local")
        self.assertEqual(config.openai_model, "example-model")

    def test_invalid_analyzer_environment_value_is_rejected(self) -> None:
        with patch.dict(os.environ, {"ENGRAIN_ANALYZER": "remote"}, clear=True):
            with self.assertRaisesRegex(ValueError, "ENGRAIN_ANALYZER must be local or openai"):
                AppConfig.from_args()

    def test_timezone_environment_and_explicit_override_are_validated(self) -> None:
        with patch.dict(os.environ, {"ENGRAIN_TIMEZONE": "Asia/Shanghai"}, clear=True):
            configured = AppConfig.from_args()
            overridden = AppConfig.from_args(timezone="UTC")

        self.assertEqual(configured.timezone, "Asia/Shanghai")
        self.assertEqual(overridden.timezone, "UTC")

        with patch.dict(os.environ, {"ENGRAIN_TIMEZONE": "Mars/Olympus"}, clear=True):
            with self.assertRaisesRegex(ValueError, "Invalid timezone"):
                AppConfig.from_args()

    def test_openai_timeout_must_be_positive_and_finite(self) -> None:
        for value in (0.0, -1.0, float("inf"), float("nan")):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "positive finite"):
                    AppConfig.from_args(openai_timeout_seconds=value)


class MCPContractTest(unittest.TestCase):
    def test_every_tool_has_concrete_input_and_output_schemas(self) -> None:
        spec = contract()

        for tool in spec["tools"]:
            with self.subTest(tool=tool["name"]):
                for schema_name in ("inputSchema", "outputSchema"):
                    schema = tool[schema_name]
                    self.assertEqual(schema["type"], "object")
                    self.assertIsInstance(schema.get("properties"), dict)
                    self.assertTrue(
                        schema["properties"],
                        f"{tool['name']} has only a placeholder {schema_name}",
                    )

    def test_practice_tools_expose_durable_session_identity(self) -> None:
        tools = {tool["name"]: tool for tool in contract()["tools"]}

        self.assertIn("complete_practice", tools)
        short_practice_output = tools["short_practice"]["outputSchema"]
        self.assertIn("session_id", short_practice_output["properties"])
        self.assertIn("session_id", short_practice_output["required"])

        completion_input = tools["complete_practice"]["inputSchema"]
        self.assertEqual(set(completion_input["required"]), {"session_id", "result"})
        self.assertEqual(
            completion_input["properties"]["result"]["enum"],
            ["again", "hard", "good", "easy"],
        )


class CLITest(unittest.TestCase):
    def test_analyze_reports_progress_without_polluting_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "profile.sqlite3"
            source_path = Path(tmp) / "session.jsonl"
            source_path.write_text(
                json.dumps({"role": "user", "content": SAMPLE_TEXT}) + "\n",
                encoding="utf-8",
            )
            import_code, _, import_stderr = run_cli(
                "--db",
                str(db_path),
                "import",
                "--loader",
                "codex",
                "--path",
                str(source_path),
            )
            self.assertEqual(import_code, 0, import_stderr)

            return_code, stdout, stderr = run_cli(
                "--db",
                str(db_path),
                "analyze",
                "--limit",
                "1",
            )

            self.assertEqual(return_code, 0, stderr)
            self.assertEqual(json.loads(stdout)["analyzed_contents"], 1)
            self.assertIn("INFO Analyzing 1 pending input(s) with the local analyzer", stderr)
            self.assertRegex(stderr, r"INFO \[1/1\] input \d+: analysis started")
            self.assertRegex(stderr, r"INFO \[1/1\] input \d+: completed in \d+\.\ds")

    def test_openai_analysis_heartbeat_logs_while_waiting(self) -> None:
        heartbeat_seen = Event()
        config = AppConfig(analyzer="openai", openai_timeout_seconds=600.0)

        with patch.object(LOGGER, "info", side_effect=lambda *_args, **_kwargs: heartbeat_seen.set()):
            with analysis_heartbeat("[1/1] input 7", config, interval_seconds=0.001):
                self.assertTrue(heartbeat_seen.wait(timeout=1.0))

    def test_invalid_cli_timezone_is_an_input_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "profile.sqlite3"

            return_code, _, stderr = run_cli(
                "--db",
                str(db_path),
                "--timezone",
                "Mars/Olympus",
                "init",
            )

            self.assertEqual(return_code, 2)
            self.assertIn("Invalid timezone", stderr)
            self.assertFalse(db_path.exists())

    def test_check_text_is_read_only_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "profile.sqlite3"

            return_code, stdout, stderr = run_cli(
                "--db",
                str(db_path),
                "check-text",
                SAMPLE_TEXT,
            )

            self.assertEqual(return_code, 0, stderr)
            payload = json.loads(stdout)
            self.assertFalse(payload["stored"])
            self.assertTrue(payload["candidates"])
            self.assertTrue(payload["events"])
            self.assertFalse(db_path.exists())

    def test_check_text_save_persists_the_occurrence_and_analysis(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "profile.sqlite3"

            return_code, stdout, stderr = run_cli(
                "--db",
                str(db_path),
                "check-text",
                SAMPLE_TEXT,
                "--save",
            )

            self.assertEqual(return_code, 0, stderr)
            payload = json.loads(stdout)
            self.assertTrue(payload["stored"])
            self.assertTrue(payload["content_created"])
            self.assertTrue(payload["occurrence_created"])
            self.assertTrue(payload["events"])
            self.assertTrue(db_path.exists())

            with sqlite3.connect(db_path) as connection:
                counts = {
                    table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                    for table in (
                        "inputs",
                        "source_occurrences",
                        "analysis_runs",
                        "learning_events",
                        "learning_observations",
                    )
                }

            self.assertEqual(counts["inputs"], 1)
            self.assertEqual(counts["source_occurrences"], 1)
            self.assertEqual(counts["analysis_runs"], 1)
            self.assertGreater(counts["learning_events"], 0)
            self.assertEqual(counts["learning_observations"], counts["learning_events"])

    def test_review_completion_and_practice_result_cli_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "profile.sqlite3"
            common = ("--db", str(db_path))

            save_code, _, save_stderr = run_cli(
                *common,
                "check-text",
                SAMPLE_TEXT,
                "--save",
            )
            self.assertEqual(save_code, 0, save_stderr)

            review_code, review_stdout, review_stderr = run_cli(
                *common,
                "review",
                "--complete",
            )
            self.assertEqual(review_code, 0, review_stderr)
            review_payload = json.loads(review_stdout.rstrip().splitlines()[-1])
            self.assertTrue(review_payload["completed"])
            self.assertTrue(review_payload["pattern_ids"])
            self.assertTrue(review_payload["observation_ids"])
            self.assertEqual(review_payload["result"], "good")
            self.assertEqual(
                set(map(int, review_payload["next_due_by_pattern"])),
                set(review_payload["pattern_ids"]),
            )

            practice_code, practice_stdout, practice_stderr = run_cli(
                *common,
                "practice",
                "--rounds",
                "3",
            )
            self.assertEqual(practice_code, 0, practice_stderr)
            match = re.search(r"^Practice session: (\d+)$", practice_stdout, re.MULTILINE)
            self.assertIsNotNone(match)
            session_id = int(match.group(1))

            result_code, result_stdout, result_stderr = run_cli(
                *common,
                "practice-result",
                "--session-id",
                str(session_id),
                "--result",
                "good",
            )
            self.assertEqual(result_code, 0, result_stderr)
            result_payload = json.loads(result_stdout)
            self.assertEqual(result_payload["session_id"], session_id)
            self.assertEqual(result_payload["result"], "good")

            with sqlite3.connect(db_path) as connection:
                session = connection.execute(
                    "SELECT result, completed_at FROM practice_sessions WHERE id = ?",
                    (session_id,),
                ).fetchone()
                reviewed_observations = connection.execute(
                    "SELECT count(*) FROM learning_observations WHERE reviewed_at IS NOT NULL"
                ).fetchone()[0]
                review_history = connection.execute(
                    "SELECT count(*) FROM review_history WHERE result = 'good'"
                ).fetchone()[0]

            self.assertEqual(session[0], "good")
            self.assertIsNotNone(session[1])
            self.assertGreater(reviewed_observations, 0)
            self.assertEqual(review_history, len(review_payload["pattern_ids"]) + 1)

    def test_review_result_option_requires_completion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            return_code, _, stderr = run_cli(
                "--db",
                str(Path(tmp) / "profile.sqlite3"),
                "review",
                "--result",
                "hard",
            )

        self.assertEqual(return_code, 2)
        self.assertIn("--result requires --complete", stderr)


def run_cli(*args: str) -> tuple[int, str, str]:
    stdout = StringIO()
    stderr = StringIO()
    with (
        patch.dict(os.environ, {"ENGRAIN_ANALYZER": "local"}, clear=True),
        redirect_stdout(stdout),
        redirect_stderr(stderr),
    ):
        return_code = main(list(args))
    return return_code, stdout.getvalue(), stderr.getvalue()


if __name__ == "__main__":
    unittest.main()
