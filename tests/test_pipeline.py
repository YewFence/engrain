from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import select

from engrain.analyze import analyze_input
from engrain.db import Store
from engrain.exporters import export_handbook
from engrain.llm import (
    LLMAnalyzerError,
    OpenAIAnalyzerConfig,
    OpenAIChatAnalyzer,
    events_from_payload,
    message_content_from_sse_lines,
)
from engrain.loaders import get_loader
from engrain.mcp_contract import contract
from engrain.models import InputRecord
from engrain.orm import LearningObservationModel, ReviewStateModel, SourceOccurrenceModel
from engrain.precheck import Prechecker
from engrain.practice import generate_practice
from engrain.review import complete_daily_review, generate_daily_review, prepare_daily_review
from engrain.sanitize import GENERATED_MARKER, prepare_input
from engrain.weekly import generate_weekly_review, week_window, weekly_stats


class PipelineTest(unittest.TestCase):
    def test_loader_keeps_only_user_english(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session.jsonl"
            rows = [
                {"role": "system", "content": "Always answer in English."},
                {"role": "assistant", "content": "I has a problem in my local."},
                {"role": "user", "content": "i has a problem and it works in my local."},
                {"role": "user", "content": "这里主要是中文 with a few English words."},
                {"role": "user", "content": f"{GENERATED_MARKER}\nI has a problem."},
            ]
            path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")

            loader = get_loader("codex")
            prepared = [prepare_input(record) for record in loader.load(path)]
            kept = [record for record in prepared if record]

            self.assertEqual(len(kept), 1)
            self.assertIn("i has a problem", kept[0].text)

    def test_codex_loader_skips_injections_and_subagents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            normal = root / "codex.jsonl"
            normal.write_text(
                "\n".join(
                    json.dumps(row)
                    for row in [
                        {
                            "timestamp": "2026-05-01T10:00:00Z",
                            "type": "session_meta",
                            "payload": {"id": "session-1", "cwd": "/tmp/project"},
                        },
                        {
                            "timestamp": "2026-05-01T10:00:01Z",
                            "type": "response_item",
                            "payload": {
                                "type": "message",
                                "role": "user",
                                "content": "# AGENTS.md instructions for /tmp/project\n<INSTRUCTIONS>Always answer in English.</INSTRUCTIONS>",
                            },
                        },
                        {
                            "timestamp": "2026-05-01T10:00:02Z",
                            "type": "response_item",
                            "payload": {
                                "type": "message",
                                "role": "user",
                                "content": "<environment_context>\n  <cwd>/tmp/project</cwd>\n</environment_context>",
                            },
                        },
                        {
                            "timestamp": "2026-05-01T10:00:03Z",
                            "type": "response_item",
                            "payload": {
                                "type": "message",
                                "role": "user",
                                "content": "i has a problem and it works in my local.",
                            },
                        },
                    ]
                ),
                encoding="utf-8",
            )
            subagent = root / "subagent.jsonl"
            subagent.write_text(
                "\n".join(
                    json.dumps(row)
                    for row in [
                        {
                            "timestamp": "2026-05-01T10:00:00Z",
                            "type": "session_meta",
                            "payload": {
                                "id": "subagent-session",
                                "cwd": "/tmp/project",
                                "source": {"subagent": {"thread_spawn": {"parent_thread_id": "parent"}}},
                            },
                        },
                        {
                            "timestamp": "2026-05-01T10:00:01Z",
                            "type": "response_item",
                            "payload": {
                                "type": "message",
                                "role": "user",
                                "content": "I has a subagent task and it works in my local.",
                            },
                        },
                    ]
                ),
                encoding="utf-8",
            )

            prepared = [prepare_input(record) for record in get_loader("codex").load(root)]
            kept = [record for record in prepared if record]

            self.assertEqual(len(kept), 1)
            self.assertEqual(kept[0].session_id, "session-1")
            self.assertIn("i has a problem", kept[0].text)

    def test_claude_loader_skips_tool_results_and_command_messages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session.jsonl"
            rows = [
                {
                    "type": "user",
                    "sessionId": "claude-session",
                    "cwd": "/tmp/project",
                    "timestamp": "2026-05-01T10:00:00Z",
                    "message": {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "content": "File written successfully and it works in my local.",
                            }
                        ],
                    },
                },
                {
                    "type": "user",
                    "sessionId": "claude-session",
                    "cwd": "/tmp/project",
                    "timestamp": "2026-05-01T10:00:01Z",
                    "message": {
                        "role": "user",
                        "content": "<command-name>/clear</command-name>\n<command-message>clear</command-message>",
                    },
                },
                {
                    "type": "user",
                    "sessionId": "claude-session",
                    "cwd": "/tmp/project",
                    "timestamp": "2026-05-01T10:00:02Z",
                    "message": {
                        "role": "user",
                        "content": "i has a problem and it works in my local.",
                    },
                },
            ]
            path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")

            prepared = [prepare_input(record) for record in get_loader("claude-code").load(path)]
            kept = [record for record in prepared if record]

            self.assertEqual(len(kept), 1)
            self.assertEqual(kept[0].session_id, "claude-session")
            self.assertIn("i has a problem", kept[0].text)

    def test_opencode_sqlite_loader_reads_user_text_parts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "opencode.db"
            conn = sqlite3.connect(db_path)
            try:
                conn.executescript(
                    """
                    CREATE TABLE message (
                        id TEXT PRIMARY KEY,
                        session_id TEXT NOT NULL,
                        time_created INTEGER NOT NULL,
                        data TEXT NOT NULL
                    );
                    CREATE TABLE part (
                        id TEXT PRIMARY KEY,
                        session_id TEXT NOT NULL,
                        message_id TEXT NOT NULL,
                        time_created INTEGER NOT NULL,
                        data TEXT NOT NULL
                    );
                    """
                )
                conn.execute(
                    "INSERT INTO message (id, session_id, time_created, data) VALUES (?, ?, ?, ?)",
                    ("msg_user", "ses_1", 1_771_061_953_000, json.dumps({"role": "user"})),
                )
                conn.execute(
                    "INSERT INTO message (id, session_id, time_created, data) VALUES (?, ?, ?, ?)",
                    ("msg_assistant", "ses_1", 1_771_061_954_000, json.dumps({"role": "assistant"})),
                )
                conn.execute(
                    "INSERT INTO part (id, session_id, message_id, time_created, data) VALUES (?, ?, ?, ?, ?)",
                    (
                        "part_user",
                        "ses_1",
                        "msg_user",
                        1_771_061_953_000,
                        json.dumps({"type": "text", "text": "i has a problem and it works in my local."}),
                    ),
                )
                conn.execute(
                    "INSERT INTO part (id, session_id, message_id, time_created, data) VALUES (?, ?, ?, ?, ?)",
                    (
                        "part_assistant",
                        "ses_1",
                        "msg_assistant",
                        1_771_061_954_000,
                        json.dumps({"type": "text", "text": "I have a problem and it works locally."}),
                    ),
                )
                conn.commit()
            finally:
                conn.close()

            prepared = [prepare_input(record) for record in get_loader("opencode").load(db_path)]
            kept = [record for record in prepared if record]

            self.assertEqual(len(kept), 1)
            self.assertEqual(kept[0].session_id, "ses_1")
            self.assertIn("i has a problem", kept[0].text)

    def test_repeated_content_keeps_distinct_source_occurrences(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                path_one = make_jsonl(tmp, "i has a problem in my local.")
                raw_one = get_loader("codex").load(path_one)[0]
                prepared_one = prepare_input(raw_one)
                self.assertIsNotNone(prepared_one)
                input_id = store.add_input(prepared_one)
                self.assertIsNotNone(input_id)

                raw_two = get_loader("codex").load(make_jsonl(tmp, "i has a problem in my local.", "session-2.jsonl"))[0]
                prepared_two = prepare_input(raw_two)
                self.assertIsNotNone(prepared_two)
                self.assertEqual(prepared_one.content_hash, prepared_two.content_hash)
                self.assertEqual(store.add_input(prepared_two), input_id)

                # Re-importing the exact same source is idempotent.
                self.assertIsNone(store.add_input(prepared_two))

                row = store.get_input(input_id)
                self.assertIsNotNone(row)
                metadata = json.loads(row["metadata"])
                self.assertEqual(metadata["source_count"], 2)
                self.assertEqual(store.stats()["source_occurrences"], 2)
            finally:
                store.close()

    def test_pipeline_creates_pattern_and_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "db.sqlite3"
            store = Store(db_path)
            store.init()
            try:
                raw = get_loader("codex").load(make_jsonl(tmp, "i has a problem in my local."))[0]
                prepared = prepare_input(raw)
                self.assertIsNotNone(prepared)
                input_id = store.add_input(prepared)
                self.assertIsNotNone(input_id)
                row = store.get_input(input_id)
                self.assertIsNotNone(row)
                issues = Prechecker().check(row["text"], input_id)
                store.add_candidates(issues)
                events = analyze_input(row, store.candidates_for_input(input_id))
                for event in events:
                    store.add_learning_event(event)
                store.mark_input_analyzed(input_id)

                stats = store.stats()
                self.assertGreaterEqual(stats["learning_events"], 2)
                self.assertGreaterEqual(stats["error_patterns"], 2)
                review = generate_daily_review(store, limit=3)
                self.assertIn(GENERATED_MARKER, review)
                self.assertIn("I have", review)
                # Rendering is read-only and repeatable.
                self.assertIn("I have", generate_daily_review(store, limit=3))
                reviewed_events = [
                    event
                    for pattern in store.all_patterns(limit=10)
                    for event in store.events_for_pattern(int(pattern["id"]), limit=10)
                    if event["reviewed_at"]
                ]
                self.assertEqual(reviewed_events, [])

                draft = prepare_daily_review(store, limit=3)
                completion = complete_daily_review(store, draft)
                self.assertGreaterEqual(len(completion.observation_ids), 1)
                reviewed_events = [
                    event
                    for pattern in store.all_patterns(limit=10)
                    for event in store.events_for_pattern(int(pattern["id"]), limit=10)
                    if event["reviewed_at"]
                ]
                self.assertGreaterEqual(len(reviewed_events), 1)
                second_review = generate_daily_review(store, limit=3)
                self.assertIn("No error patterns are due for review yet.", second_review)
                with store.session_factory.begin() as session:
                    states = list(
                        session.scalars(
                            select(ReviewStateModel).where(
                                ReviewStateModel.object_id.in_(completion.pattern_ids)
                            )
                        )
                    )
                    for state in states:
                        state.due_at = "2000-01-01T00:00:00+00:00"
                repeated_draft = prepare_daily_review(store, limit=3)
                self.assertTrue(repeated_draft.items)
                self.assertTrue(all(not item.observation_ids for item in repeated_draft.items))
                self.assertIn("I have", repeated_draft.markdown)
                repeated_completion = complete_daily_review(store, repeated_draft, result="hard")
                self.assertEqual(repeated_completion.observation_ids, ())
                self.assertTrue(repeated_completion.next_due_by_pattern)
                repeated_occurrence = prepare_input(
                    InputRecord(
                        source_type="codex",
                        source_id="new-occurrence-after-review",
                        source_path="/tmp/new-occurrence.jsonl",
                        session_id="new-session",
                        created_at="2026-07-14T12:00:00+00:00",
                        text="i has a problem in my local.",
                    )
                )
                assert repeated_occurrence is not None
                reingested = store.ingest_input(repeated_occurrence)
                self.assertFalse(reingested.content_created)
                reactivated_draft = prepare_daily_review(store, limit=3)
                self.assertTrue(reactivated_draft.items)
                self.assertTrue(all(item.observation_ids for item in reactivated_draft.items))
                handbook_path = export_handbook(store, Path(tmp) / "exports")
                handbook = handbook_path.read_text(encoding="utf-8")
                self.assertIn(GENERATED_MARKER, handbook)
                self.assertIn("Practice:", handbook)
            finally:
                store.close()

    def test_openai_chat_analyzer_parses_structured_events(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                raw = get_loader("codex").load(make_jsonl(tmp, "Can you help me to fix this issue in my local?"))[0]
                prepared = prepare_input(raw)
                self.assertIsNotNone(prepared)
                input_id = store.add_input(prepared)
                self.assertIsNotNone(input_id)
                row = store.get_input(input_id)
                self.assertIsNotNone(row)
                issues = Prechecker().check(row["text"], input_id)
                store.add_candidates(issues)

                analyzer = OpenAIChatAnalyzer(OpenAIAnalyzerConfig(api_key="test", model="gpt-test"))
                analyzer_response = {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "events": [
                                            {
                                                "original_text": "A model-supplied value must not replace the source.",
                                                "natural_text": "Could you help me fix this issue locally?",
                                                "issue_type": "tone",
                                                "explanation": "Could you help me is smoother, and help takes a bare verb.",
                                                "reusable_rule": "Use Could you help me plus a bare verb for polite requests.",
                                                "similar_expressions": [
                                                    "Could you help me debug this?",
                                                    "Could you help me understand this failure?",
                                                ],
                                                "practice_type": "request-polishing",
                                                "severity": 3,
                                                "review_priority": 4.4,
                                                "output_markdown": True,
                                                "output_anki": True,
                                                "ignored": False,
                                            },
                                            {
                                                "ignored": True,
                                                "issue_type": "style",
                                                "explanation": "Low-value issue.",
                                                "reusable_rule": "Ignore low-value issue.",
                                            },
                                        ]
                                    }
                                )
                            }
                        }
                    ]
                }
                from engrain import llm

                original_post = llm.post_openai_chat_completions
                llm.post_openai_chat_completions = lambda config, payload, **_kwargs: analyzer_response
                try:
                    events = analyzer.analyze(row, store.candidates_for_input(input_id))
                finally:
                    llm.post_openai_chat_completions = original_post

                self.assertEqual(len(events), 1)
                self.assertEqual(events[0].generated_by, "openai-chat-completions")
                self.assertEqual(events[0].original_text, row["text"])
                self.assertEqual(events[0].natural_text, "Could you help me fix this issue locally?")
                self.assertTrue(events[0].output_anki)
            finally:
                store.close()

    def test_openai_events_are_deduplicated_by_pattern_identity(self) -> None:
        input_row = {
            "id": 17,
            "source_type": "test",
            "source_id": "message",
            "source_path": "/private/session.jsonl",
            "session_id": "session",
            "text": "This is a sufficiently long English sentence for analysis.",
        }

        def item(pattern_key: str, rule: str, natural_text: str) -> dict[str, object]:
            return {
                "pattern_key": pattern_key,
                "natural_text": natural_text,
                "issue_type": "grammar",
                "explanation": "A reusable explanation.",
                "reusable_rule": rule,
                "severity": 3,
                "review_priority": 3.0,
            }

        events = events_from_payload(
            input_row,
            [
                item("model:first", "The same display wording.", "First correction."),
                item("model:second", "The same display wording.", "Second correction."),
                item("model:first", "Updated display wording.", "Duplicate correction."),
            ],
        )

        self.assertEqual([event.pattern_key for event in events], ["model:first", "model:second"])
        self.assertEqual(
            [event.natural_text for event in events],
            ["First correction.", "Second correction."],
        )

    def test_practice_records_latest_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                raw = get_loader("codex").load(make_jsonl(tmp, "i has a problem in my local."))[0]
                prepared = prepare_input(raw)
                self.assertIsNotNone(prepared)
                input_id = store.add_input(prepared)
                self.assertIsNotNone(input_id)
                row = store.get_input(input_id)
                self.assertIsNotNone(row)
                issues = Prechecker().check(row["text"], input_id)
                store.add_candidates(issues)
                events = analyze_input(row, store.candidates_for_input(input_id))
                for event in events:
                    store.add_learning_event(event)
                store.mark_input_analyzed(input_id)

                pattern_id, prompt = generate_practice(store, rounds=4)
                self.assertIsNotNone(pattern_id)
                self.assertIn("After practice", prompt)
                updated = store.record_latest_practice_result(int(pattern_id), "good")
                self.assertTrue(updated)
                session = store.latest_practice_session(int(pattern_id))
                self.assertIsNotNone(session)
                self.assertEqual(session["result"], "good")
            finally:
                store.close()

    def test_mcp_contract_declares_privacy_and_schemas(self) -> None:
        spec = contract()
        self.assertIn("raw_history_policy", spec["privacy"])
        self.assertIn("LearningEvent", spec["schemas"])
        self.assertIn("ReviewState", spec["schemas"])
        for tool in spec["tools"]:
            self.assertIn("request", tool)
            self.assertIn("response", tool)
            self.assertIn("errors", tool)
            self.assertIn("privacy", tool)

    def test_weekly_stats_aggregate_previous_week_and_review_results(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                window = week_window()
                current_stamp = f"{window.start.isoformat()} 12:00:00"
                previous_stamp = f"{window.previous_start.isoformat()} 12:00:00"
                samples = [
                    "i has a problem in my local.",
                    "i has a failing test in my local.",
                    "i has a build error in my local.",
                ]
                for index, sample in enumerate(samples):
                    raw = get_loader("codex").load(make_jsonl(tmp, sample, f"session-{index}.jsonl"))[0]
                    prepared = prepare_input(raw)
                    self.assertIsNotNone(prepared)
                    input_id = store.add_input(prepared)
                    self.assertIsNotNone(input_id)
                    row = store.get_input(input_id)
                    self.assertIsNotNone(row)
                    issues = Prechecker().check(row["text"], input_id)
                    store.add_candidates(issues)
                    events = analyze_input(row, store.candidates_for_input(input_id))
                    for event in events:
                        store.add_learning_event(event)
                    store.mark_input_analyzed(input_id)

                patterns = store.all_patterns(limit=10)
                pattern = patterns[0]
                occurrences = list(
                    store.session.query(SourceOccurrenceModel).order_by(SourceOccurrenceModel.id.asc())
                )
                self.assertEqual(len(occurrences), 3)
                for occurrence in occurrences[:2]:
                    occurrence.occurred_at = previous_stamp
                occurrences[2].occurred_at = current_stamp
                observations = list(store.session.query(LearningObservationModel))
                occurrence_times = {int(row.id): row.occurred_at for row in occurrences}
                for observation in observations:
                    observation.occurred_at = occurrence_times[int(observation.occurrence_id)]
                store.session.commit()
                store.record_review("pattern", int(pattern["id"]), "again", current_stamp, 1.0, 5.0)

                stats = weekly_stats(store, limit=5)
                self.assertEqual(stats["totals"]["pattern_count"], len(patterns))
                target_focus = next(item for item in stats["focus_patterns"] if item["id"] == int(pattern["id"]))
                self.assertEqual(target_focus["event_count"], 1)
                self.assertEqual(target_focus["previous_event_count"], 2)
                target_improved = next(item for item in stats["improved_patterns"] if item["id"] == int(pattern["id"]))
                self.assertEqual(target_improved["previous_event_count"], 2)
                self.assertEqual(target_improved["event_count"], 1)
                self.assertEqual(stats["review_struggles"][0]["again"], 1)
            finally:
                store.close()

    def test_weekly_review_uses_openai_renderer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite3")
            store.init()
            try:
                raw = get_loader("codex").load(make_jsonl(tmp, "i has a problem in my local."))[0]
                prepared = prepare_input(raw)
                self.assertIsNotNone(prepared)
                input_id = store.add_input(prepared)
                self.assertIsNotNone(input_id)
                row = store.get_input(input_id)
                self.assertIsNotNone(row)
                issues = Prechecker().check(row["text"], input_id)
                store.add_candidates(issues)
                events = analyze_input(row, store.candidates_for_input(input_id))
                for event in events:
                    store.add_learning_event(event)
                store.mark_input_analyzed(input_id)

                from engrain import weekly

                original_post = weekly.post_openai_chat_completions
                weekly.post_openai_chat_completions = lambda config, payload: {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "markdown": "# Weekly Review\n\n## Focus Patterns\n\n- Example\n",
                                    }
                                )
                            }
                        }
                    ]
                }
                try:
                    markdown = generate_weekly_review(
                        store,
                        limit=3,
                        openai_config=OpenAIAnalyzerConfig(api_key="test", model="gpt-test"),
                    )
                finally:
                    weekly.post_openai_chat_completions = original_post

                self.assertIn(GENERATED_MARKER, markdown)
                self.assertIn("Weekly Review", markdown)
                self.assertIn("Focus Patterns", markdown)
            finally:
                store.close()

    def test_openai_streaming_parser_joins_delta_content(self) -> None:
        lines = [
            b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n',
            b'data: {"choices":[{"delta":{"content":"{\\"events\\":"}}]}\n',
            b'data: {"choices":[{"delta":{"content":"[]}"}}]}\n',
            b"data: [DONE]\n",
        ]

        self.assertEqual(message_content_from_sse_lines(lines), '{"events":[]}')

    def test_openai_streaming_parser_requires_done_marker(self) -> None:
        lines = [
            b'data: {"choices":[{"delta":{"content":"{\\"events\\":[]}"}}]}\n',
        ]

        with self.assertRaisesRegex(LLMAnalyzerError, "ended before"):
            message_content_from_sse_lines(lines)

    def test_openai_streaming_parser_rejects_truncated_content(self) -> None:
        lines = [
            b'data: {"choices":[{"delta":{"content":"{\\"events\\":"}}]}\n',
            b'data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n',
            b"data: [DONE]\n",
        ]

        with self.assertRaisesRegex(LLMAnalyzerError, "length"):
            message_content_from_sse_lines(lines)


def make_jsonl(tmp: str, content: str, name: str = "session.jsonl") -> Path:
    path = Path(tmp) / name
    path.write_text(json.dumps({"role": "user", "content": content}), encoding="utf-8")
    return path


if __name__ == "__main__":
    unittest.main()
