from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from .models import CandidateIssue, LearningEvent, utc_now

SCHEMA_VERSION = 1


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")

    def close(self) -> None:
        self.conn.close()

    def init(self) -> None:
        with self.conn:
            self.conn.executescript(SCHEMA)
            self.conn.execute(
                "INSERT OR REPLACE INTO schema_meta(key, value) VALUES (?, ?)",
                ("schema_version", str(SCHEMA_VERSION)),
            )

    def add_input(self, record: Any) -> int | None:
        with self.conn:
            cursor = self.conn.execute(
                """
                INSERT OR IGNORE INTO inputs(
                    source_type, source_id, source_path, created_at, session_id,
                    text, context_tags, desensitized, analyzed, content_hash, metadata
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.source_type,
                    record.source_id,
                    record.source_path,
                    record.created_at,
                    record.session_id,
                    record.text,
                    json.dumps(record.context_tags, ensure_ascii=True),
                    int(record.desensitized),
                    int(record.analyzed),
                    record.content_hash,
                    json.dumps(record.metadata, ensure_ascii=True),
                ),
            )
            if cursor.rowcount == 0:
                self.merge_duplicate_source(record)
                return None
            return int(cursor.lastrowid)

    def merge_duplicate_source(self, record: Any) -> None:
        row = self.conn.execute(
            "SELECT id, metadata FROM inputs WHERE content_hash = ?",
            (record.content_hash,),
        ).fetchone()
        if not row:
            return
        try:
            metadata = json.loads(row["metadata"])
        except json.JSONDecodeError:
            metadata = {}
        duplicate_sources = metadata.get("duplicate_sources")
        if not isinstance(duplicate_sources, list):
            duplicate_sources = []
        summary = record.source_summary() if hasattr(record, "source_summary") else f"{record.source_type}:{record.source_id}"
        if summary not in duplicate_sources:
            duplicate_sources.append(summary)
        metadata["duplicate_sources"] = duplicate_sources
        metadata["source_count"] = 1 + len(duplicate_sources)
        self.conn.execute(
            "UPDATE inputs SET metadata = ? WHERE id = ?",
            (json.dumps(metadata, ensure_ascii=True), row["id"]),
        )

    def get_input(self, input_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM inputs WHERE id = ?", (input_id,)).fetchone()

    def pending_inputs(self, limit: int = 100) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                """
                SELECT * FROM inputs
                WHERE analyzed = 0
                ORDER BY created_at ASC, id ASC
                LIMIT ?
                """,
                (limit,),
            )
        )

    def mark_input_analyzed(self, input_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE inputs SET analyzed = 1 WHERE id = ?", (input_id,))

    def add_candidates(self, issues: Iterable[CandidateIssue]) -> int:
        count = 0
        with self.conn:
            for issue in issues:
                self.conn.execute(
                    """
                    INSERT INTO candidate_issues(
                        input_id, rule_id, category, message, offset, length,
                        replacements, confidence, raw_payload
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        issue.input_id,
                        issue.rule_id,
                        issue.category,
                        issue.message,
                        issue.offset,
                        issue.length,
                        json.dumps(issue.replacements, ensure_ascii=True),
                        issue.confidence,
                        json.dumps(issue.raw_payload, ensure_ascii=True),
                    ),
                )
                count += 1
        return count

    def candidates_for_input(self, input_id: int) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM candidate_issues WHERE input_id = ? ORDER BY confidence DESC, id ASC",
                (input_id,),
            )
        )

    def add_learning_event(self, event: LearningEvent) -> int:
        pattern_id = self.upsert_pattern(event)
        with self.conn:
            cursor = self.conn.execute(
                """
                INSERT INTO learning_events(
                    input_id, pattern_id, original_text, natural_text, issue_type,
                    explanation, reusable_rule, similar_expressions, practice_type,
                    severity, review_priority, output_markdown, output_anki,
                    source_summary, generated_by, ignored
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.input_id,
                    pattern_id,
                    event.original_text,
                    event.natural_text,
                    event.issue_type,
                    event.explanation,
                    event.reusable_rule,
                    json.dumps(event.similar_expressions, ensure_ascii=True),
                    event.practice_type,
                    event.severity,
                    event.review_priority,
                    int(event.output_markdown),
                    int(event.output_anki),
                    event.source_summary,
                    event.generated_by,
                    int(event.ignored),
                ),
            )
            event_id = int(cursor.lastrowid)
            self.conn.execute(
                "UPDATE error_patterns SET example_event_id = COALESCE(example_event_id, ?) WHERE id = ?",
                (event_id, pattern_id),
            )
            self.ensure_review_state("pattern", pattern_id, event.review_priority)
            return event_id

    def upsert_pattern(self, event: LearningEvent) -> int:
        signature = pattern_signature(event.issue_type, event.reusable_rule)
        title = event.reusable_rule[:96]
        now = utc_now()
        with self.conn:
            existing = self.conn.execute(
                "SELECT id, trigger_count, priority FROM error_patterns WHERE signature = ?",
                (signature,),
            ).fetchone()
            if existing:
                trigger_count = int(existing["trigger_count"]) + 1
                priority = max(float(existing["priority"]), event.review_priority) + 0.1
                self.conn.execute(
                    """
                    UPDATE error_patterns
                    SET trigger_count = ?, priority = ?, severity = MAX(severity, ?),
                        last_triggered_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (trigger_count, priority, event.severity, now, now, existing["id"]),
                )
                return int(existing["id"])

            cursor = self.conn.execute(
                """
                INSERT INTO error_patterns(
                    signature, title, issue_type, reusable_rule, severity, priority,
                    trigger_count, last_triggered_at, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    signature,
                    title,
                    event.issue_type,
                    event.reusable_rule,
                    event.severity,
                    event.review_priority,
                    now,
                    now,
                    now,
                ),
            )
            return int(cursor.lastrowid)

    def ensure_review_state(self, object_type: str, object_id: int, priority: float = 1.0) -> None:
        now = utc_now()
        with self.conn:
            self.conn.execute(
                """
                INSERT OR IGNORE INTO review_states(
                    object_type, object_id, stability, difficulty, due_at, lapse_count
                )
                VALUES (?, ?, ?, ?, ?, 0)
                """,
                (object_type, object_id, max(1.0, priority), 5.0, now),
            )

    def due_patterns(self, limit: int = 20) -> list[sqlite3.Row]:
        now = utc_now()
        return list(
            self.conn.execute(
                """
                SELECT p.*, rs.stability, rs.difficulty, rs.due_at, rs.lapse_count
                FROM error_patterns p
                JOIN review_states rs ON rs.object_type = 'pattern' AND rs.object_id = p.id
                WHERE rs.due_at <= ?
                  AND (p.cooldown_until IS NULL OR p.cooldown_until <= ?)
                ORDER BY p.priority DESC, p.trigger_count DESC, rs.lapse_count DESC
                LIMIT ?
                """,
                (now, now, limit),
            )
        )

    def pattern_with_review_state(self, pattern_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            """
            SELECT p.*, rs.stability, rs.difficulty, rs.due_at, rs.lapse_count
            FROM error_patterns p
            JOIN review_states rs ON rs.object_type = 'pattern' AND rs.object_id = p.id
            WHERE p.id = ?
            """,
            (pattern_id,),
        ).fetchone()

    def top_patterns_for_review(self, day_prefix: str | None = None, limit: int = 3) -> list[sqlite3.Row]:
        date_filter = ""
        params: list[Any] = [utc_now()]
        if day_prefix:
            date_filter = "AND substr(e.created_at, 1, 10) = ?"
            params.append(day_prefix)
        params.append(limit)
        return list(
            self.conn.execute(
                f"""
                SELECT
                    p.*,
                    COUNT(e.id) AS event_count,
                    GROUP_CONCAT(e.id) AS event_ids
                FROM error_patterns p
                JOIN learning_events e ON e.pattern_id = p.id
                WHERE e.ignored = 0
                  AND (p.cooldown_until IS NULL OR p.cooldown_until <= ?)
                  {date_filter}
                GROUP BY p.id
                ORDER BY p.priority DESC, p.trigger_count DESC, p.last_triggered_at DESC
                LIMIT ?
                """,
                params,
            )
        )

    def events_for_pattern(self, pattern_id: int, limit: int = 3) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                """
                SELECT e.*, i.source_type, i.source_id, i.source_path, i.session_id
                FROM learning_events e
                JOIN inputs i ON i.id = e.input_id
                WHERE e.pattern_id = ? AND e.ignored = 0
                ORDER BY e.created_at DESC
                LIMIT ?
                """,
                (pattern_id, limit),
            )
        )

    def all_patterns(self, limit: int = 100) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                """
                SELECT * FROM error_patterns
                ORDER BY priority DESC, trigger_count DESC, last_triggered_at DESC
                LIMIT ?
                """,
                (limit,),
            )
        )

    def set_pattern_cooldown(self, pattern_id: int, cooldown_until: str) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE error_patterns SET cooldown_until = ?, updated_at = ? WHERE id = ?",
                (cooldown_until, utc_now(), pattern_id),
            )

    def record_review(self, object_type: str, object_id: int, result: str, next_due: str, stability: float, difficulty: float) -> None:
        now = utc_now()
        lapse_delta = 1 if result == "again" else 0
        with self.conn:
            self.conn.execute(
                """
                UPDATE review_states
                SET due_at = ?, stability = ?, difficulty = ?, last_reviewed_at = ?,
                    last_result = ?, lapse_count = lapse_count + ?
                WHERE object_type = ? AND object_id = ?
                """,
                (next_due, stability, difficulty, now, result, lapse_delta, object_type, object_id),
            )
            self.conn.execute(
                """
                INSERT INTO review_history(object_type, object_id, result, reviewed_at, next_due)
                VALUES (?, ?, ?, ?, ?)
                """,
                (object_type, object_id, result, now, next_due),
            )

    def add_practice_session(self, pattern_id: int, prompt: str, rounds: int, result: str | None = None) -> int:
        with self.conn:
            cursor = self.conn.execute(
                """
                INSERT INTO practice_sessions(pattern_id, prompt, rounds, result)
                VALUES (?, ?, ?, ?)
                """,
                (pattern_id, prompt, rounds, result),
            )
            return int(cursor.lastrowid)

    def stats(self) -> dict[str, int]:
        keys = {
            "inputs": "SELECT COUNT(*) FROM inputs",
            "pending_inputs": "SELECT COUNT(*) FROM inputs WHERE analyzed = 0",
            "candidate_issues": "SELECT COUNT(*) FROM candidate_issues",
            "learning_events": "SELECT COUNT(*) FROM learning_events",
            "error_patterns": "SELECT COUNT(*) FROM error_patterns",
        }
        return {name: int(self.conn.execute(sql).fetchone()[0]) for name, sql in keys.items()}


def pattern_signature(issue_type: str, reusable_rule: str) -> str:
    normalized = " ".join(reusable_rule.lower().strip().split())
    return f"{issue_type.lower().strip()}::{normalized}"


SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inputs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    session_id TEXT NOT NULL,
    text TEXT NOT NULL,
    context_tags TEXT NOT NULL DEFAULT '[]',
    desensitized INTEGER NOT NULL DEFAULT 0,
    analyzed INTEGER NOT NULL DEFAULT 0,
    content_hash TEXT NOT NULL UNIQUE,
    metadata TEXT NOT NULL DEFAULT '{}',
    inserted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS candidate_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    input_id INTEGER NOT NULL REFERENCES inputs(id) ON DELETE CASCADE,
    rule_id TEXT NOT NULL,
    category TEXT NOT NULL,
    message TEXT NOT NULL,
    offset INTEGER NOT NULL,
    length INTEGER NOT NULL,
    replacements TEXT NOT NULL DEFAULT '[]',
    confidence REAL NOT NULL DEFAULT 0.5,
    raw_payload TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS error_patterns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    signature TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    issue_type TEXT NOT NULL,
    reusable_rule TEXT NOT NULL,
    severity INTEGER NOT NULL,
    priority REAL NOT NULL,
    trigger_count INTEGER NOT NULL DEFAULT 1,
    example_event_id INTEGER,
    last_triggered_at TEXT NOT NULL,
    cooldown_until TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS learning_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    input_id INTEGER NOT NULL REFERENCES inputs(id) ON DELETE CASCADE,
    pattern_id INTEGER REFERENCES error_patterns(id) ON DELETE SET NULL,
    original_text TEXT NOT NULL,
    natural_text TEXT NOT NULL,
    issue_type TEXT NOT NULL,
    explanation TEXT NOT NULL,
    reusable_rule TEXT NOT NULL,
    similar_expressions TEXT NOT NULL DEFAULT '[]',
    practice_type TEXT NOT NULL,
    severity INTEGER NOT NULL,
    review_priority REAL NOT NULL,
    output_markdown INTEGER NOT NULL DEFAULT 1,
    output_anki INTEGER NOT NULL DEFAULT 0,
    user_confirmed INTEGER NOT NULL DEFAULT 0,
    reviewed_in_daily INTEGER NOT NULL DEFAULT 0,
    ignored INTEGER NOT NULL DEFAULT 0,
    source_summary TEXT NOT NULL,
    generated_by TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS review_states (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    object_type TEXT NOT NULL,
    object_id INTEGER NOT NULL,
    stability REAL NOT NULL DEFAULT 1.0,
    difficulty REAL NOT NULL DEFAULT 5.0,
    due_at TEXT NOT NULL,
    last_reviewed_at TEXT,
    last_result TEXT,
    lapse_count INTEGER NOT NULL DEFAULT 0,
    UNIQUE(object_type, object_id)
);

CREATE TABLE IF NOT EXISTS review_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    object_type TEXT NOT NULL,
    object_id INTEGER NOT NULL,
    result TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    next_due TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS practice_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern_id INTEGER NOT NULL REFERENCES error_patterns(id) ON DELETE CASCADE,
    prompt TEXT NOT NULL,
    rounds INTEGER NOT NULL,
    result TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_inputs_analyzed ON inputs(analyzed, created_at);
CREATE INDEX IF NOT EXISTS idx_events_pattern ON learning_events(pattern_id, created_at);
CREATE INDEX IF NOT EXISTS idx_patterns_priority ON error_patterns(priority DESC, trigger_count DESC);
CREATE INDEX IF NOT EXISTS idx_review_due ON review_states(object_type, due_at);
"""
