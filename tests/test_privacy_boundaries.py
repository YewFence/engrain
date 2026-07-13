from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from engrain.exporters import export_daily_review, export_handbook, export_weekly_review
from engrain.db import Store
from engrain.llm import (
    OpenAIAnalyzerConfig,
    OpenAIChatAnalyzer,
    post_openai_chat_completions,
    stream_openai_chat_completions,
)
from engrain.models import InputRecord, LearningEvent
from engrain.privacy import LOCAL_PATH_PLACEHOLDER, public_source_summary_from_stored
from engrain.sanitize import GENERATED_MARKER, redact_sensitive
from engrain.weekly import render_weekly_review_openai


SECRET_PATH = "/home/yewfence/.codex/sessions/2026/07/10/session.jsonl"
CUSTOM_MOUNT_PATH = "/data/private/project/session.jsonl"
LEGACY_SOURCE = f"codex:session-42:message-9@{SECRET_PATH}"
PUBLIC_SOURCE_RE = re.compile(r"codex#[0-9a-f]{16}")


class LegacySourceStore:
    pattern = {
        "id": 7,
        "title": "Subject verb agreement",
        "issue_type": "grammar",
        "reusable_rule": "Use I have, not I has.",
        "priority": 5.0,
        "severity": 4,
        "trigger_count": 2,
        "event_ids": [11],
    }
    event = {
        "id": 11,
        "original_text": "I has a problem.",
        "natural_text": "I have a problem.",
        "source_summary": LEGACY_SOURCE,
    }

    def top_patterns_for_review(
        self,
        start_at: str | None,
        end_at: str | None,
        limit: int,
    ) -> list[dict[str, object]]:
        del start_at, end_at, limit
        return [dict(self.pattern)]

    def events_for_pattern_between(
        self,
        pattern_id: int,
        start_date: str,
        end_date: str,
        limit: int,
    ) -> list[dict[str, object]]:
        del pattern_id, start_date, end_date, limit
        return [dict(self.event)]

    def all_patterns(self, limit: int) -> list[dict[str, object]]:
        del limit
        return [dict(self.pattern)]

    def events_for_pattern(self, pattern_id: int, limit: int) -> list[dict[str, object]]:
        del pattern_id, limit
        return [dict(self.event)]


class PrivacyBoundaryTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "POSIX file modes are required")
    def test_database_and_exports_are_owner_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            database = root / "data" / "profile.sqlite3"
            store = Store(database)
            store.init()
            try:
                exported = export_daily_review(
                    LegacySourceStore(),
                    root / "exports",
                    day="2026-07-10",
                )
            finally:
                store.close()

            self.assertEqual(stat.S_IMODE(database.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(exported.stat().st_mode), 0o600)

    def test_assignment_secret_sets_the_redaction_flag(self) -> None:
        sanitized, changed = redact_sensitive(
            "The deployment fails when api_key=extremely-sensitive-value is configured."
        )

        self.assertTrue(changed)
        self.assertNotIn("extremely-sensitive-value", sanitized)
        self.assertIn("api_key=<SECRET_1>", sanitized)

    def test_public_source_summary_is_stable_and_keeps_local_path_private(self) -> None:
        record = InputRecord(
            source_type="codex",
            source_id="message-9",
            source_path=SECRET_PATH,
            created_at="2026-07-10T09:00:00+00:00",
            session_id="session-42",
            text="I has a problem.",
        )
        moved_record = InputRecord(
            source_type="codex",
            source_id="message-9",
            source_path="/tmp/copied-session.jsonl",
            created_at=record.created_at,
            session_id="session-42",
            text=record.text,
        )

        summary = record.source_summary()

        self.assertRegex(summary, PUBLIC_SOURCE_RE)
        self.assertEqual(summary, moved_record.source_summary())
        self.assertNotIn(SECRET_PATH, summary)
        self.assertEqual(record.source_path, SECRET_PATH)
        self.assertEqual(public_source_summary_from_stored(LEGACY_SOURCE), summary)

    def test_learning_event_normalizes_legacy_source_summary_on_creation(self) -> None:
        event = LearningEvent(
            input_id=1,
            original_text="I has a problem.",
            natural_text="I have a problem.",
            issue_type="grammar",
            explanation="I takes have.",
            reusable_rule="Use I have.",
            similar_expressions=[],
            practice_type="rewrite",
            severity=4,
            review_priority=5.0,
            output_markdown=True,
            output_anki=True,
            source_summary=LEGACY_SOURCE,
        )

        self.assertRegex(event.source_summary, PUBLIC_SOURCE_RE)
        self.assertNotIn(SECRET_PATH, event.source_summary)

    def test_openai_analyzer_payload_redacts_paths_at_every_nested_level(self) -> None:
        analyzer = OpenAIChatAnalyzer(OpenAIAnalyzerConfig(api_key="test", model="gpt-test"))
        input_row = {
            "id": 1,
            "text": f"Please inspect {SECRET_PATH} before retrying.",
            "source_type": "codex",
            "session_id": "session-42",
            "source_id": "message-9",
            "source_path": SECRET_PATH,
        }
        candidate_rows = [
            {
                "rule_id": "TEST_RULE",
                "category": "test",
                "message": "Test candidate",
                "offset": 0,
                "length": 1,
                "replacements": [],
                "confidence": 0.8,
                "raw_payload": {
                    "debug_file": SECRET_PATH,
                    "custom_mount": CUSTOM_MOUNT_PATH,
                    "source": LEGACY_SOURCE,
                },
            }
        ]

        payload = analyzer._request_payload(input_row, candidate_rows)
        serialized = json.dumps(payload, ensure_ascii=False)
        user_data = json.loads(payload["messages"][1]["content"])

        self.assertNotIn(SECRET_PATH, serialized)
        self.assertNotIn(CUSTOM_MOUNT_PATH, serialized)
        self.assertRegex(user_data["source_summary"], PUBLIC_SOURCE_RE)
        self.assertRegex(user_data["candidate_issues"][0]["raw_payload"]["source"], PUBLIC_SOURCE_RE)
        self.assertIn(LOCAL_PATH_PLACEHOLDER, serialized)

    def test_openai_network_boundary_rechecks_arbitrary_payloads(self) -> None:
        captured: dict[str, object] = {}

        def fake_stream(
            config: OpenAIAnalyzerConfig,
            payload: dict[str, object],
            **_kwargs: object,
        ) -> dict[str, object]:
            del config
            captured.update(payload)
            return {"choices": [{"message": {"content": '{"events": []}'}}]}

        payload = {"stream": True, "messages": [{"role": "user", "content": f"Read {SECRET_PATH}"}]}
        with patch("engrain.llm.stream_openai_chat_completions", side_effect=fake_stream):
            post_openai_chat_completions(OpenAIAnalyzerConfig(api_key="test", model="gpt-test"), payload)

        self.assertNotIn(SECRET_PATH, json.dumps(captured, ensure_ascii=False))
        self.assertIn(LOCAL_PATH_PLACEHOLDER, json.dumps(captured, ensure_ascii=False))

    def test_openai_stream_reports_activity_and_assembles_content(self) -> None:
        chunks = [
            SimpleNamespace(
                choices=[SimpleNamespace(finish_reason=None, delta=SimpleNamespace(content='{"events":'))]
            ),
            SimpleNamespace(
                choices=[SimpleNamespace(finish_reason="stop", delta=SimpleNamespace(content="[]}"))]
            ),
        ]
        client = MagicMock()
        client.chat.completions.create.return_value = iter(chunks)
        activity_count = 0

        def record_activity() -> None:
            nonlocal activity_count
            activity_count += 1

        with patch("engrain.llm.OpenAI") as openai:
            openai.return_value.__enter__.return_value = client
            response = stream_openai_chat_completions(
                OpenAIAnalyzerConfig(api_key="test", model="gpt-test"),
                {"model": "gpt-test", "stream": True},
                on_stream_activity=record_activity,
            )

        self.assertEqual(activity_count, 2)
        self.assertEqual(response["choices"][0]["message"]["content"], '{"events":[]}')

    def test_openai_analyzer_requests_streaming_json(self) -> None:
        analyzer = OpenAIChatAnalyzer(OpenAIAnalyzerConfig(api_key="test", model="gpt-test"))
        payload = analyzer._request_payload(
            {
                "id": 1,
                "text": "This is a sufficiently long English sentence for analysis.",
                "source_type": "test",
                "session_id": "session",
                "source_id": "message",
                "source_path": SECRET_PATH,
            },
            [],
        )

        self.assertIs(payload["stream"], True)

    def test_weekly_openai_payload_and_response_do_not_expose_paths(self) -> None:
        captured: dict[str, object] = {}
        stats = {
            "week": {"start": "2026-07-06", "end": "2026-07-13"},
            "focus_patterns": [
                {
                    "title": "Agreement",
                    "examples": [{"source": LEGACY_SOURCE, "debug_file": SECRET_PATH}],
                }
            ],
        }

        def fake_post(config: OpenAIAnalyzerConfig, payload: dict[str, object]) -> dict[str, object]:
            del config
            captured.update(payload)
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {"markdown": f"# Weekly Review\n\nInternal path: {SECRET_PATH}"}
                            )
                        }
                    }
                ]
            }

        with patch("engrain.weekly.post_openai_chat_completions", side_effect=fake_post):
            markdown = render_weekly_review_openai(
                stats,
                OpenAIAnalyzerConfig(api_key="test", model="gpt-test"),
            )

        serialized = json.dumps(captured, ensure_ascii=False)
        user_data = json.loads(captured["messages"][1]["content"])
        self.assertNotIn(SECRET_PATH, serialized)
        self.assertRegex(user_data["focus_patterns"][0]["examples"][0]["source"], PUBLIC_SOURCE_RE)
        self.assertNotIn(SECRET_PATH, markdown)
        self.assertIn(LOCAL_PATH_PLACEHOLDER, markdown)

    def test_all_markdown_export_boundaries_strip_legacy_paths(self) -> None:
        store = LegacySourceStore()
        with tempfile.TemporaryDirectory() as tmp:
            export_dir = Path(tmp)
            daily = export_daily_review(store, export_dir, day="2026-07-10")
            handbook = export_handbook(store, export_dir)
            with patch(
                "engrain.exporters.generate_weekly_review",
                return_value=f"{GENERATED_MARKER}\n# Weekly Review\n\nSource: {LEGACY_SOURCE}",
            ):
                weekly = export_weekly_review(store, export_dir, week="2026-07-10")

            for path in (daily, handbook, weekly):
                content = path.read_text(encoding="utf-8")
                self.assertNotIn(SECRET_PATH, content)

            self.assertRegex(daily.read_text(encoding="utf-8"), PUBLIC_SOURCE_RE)
            self.assertRegex(handbook.read_text(encoding="utf-8"), PUBLIC_SOURCE_RE)
            self.assertRegex(weekly.read_text(encoding="utf-8"), PUBLIC_SOURCE_RE)


if __name__ == "__main__":
    unittest.main()
