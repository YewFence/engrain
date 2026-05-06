from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from english_learn.analyze import analyze_input
from english_learn.db import Store
from english_learn.loaders import get_loader
from english_learn.precheck import Prechecker
from english_learn.review import generate_daily_review
from english_learn.sanitize import GENERATED_MARKER, prepare_input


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
            finally:
                store.close()


def make_jsonl(tmp: str, content: str) -> Path:
    path = Path(tmp) / "session.jsonl"
    path.write_text(json.dumps({"role": "user", "content": content}), encoding="utf-8")
    return path


if __name__ == "__main__":
    unittest.main()
