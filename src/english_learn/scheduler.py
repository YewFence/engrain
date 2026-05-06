from __future__ import annotations

from datetime import UTC, datetime, timedelta
from sqlite3 import Row


RESULT_INTERVALS = {
    "again": 0.2,
    "hard": 1.0,
    "good": 2.5,
    "easy": 4.0,
}


def schedule_review(row: Row, result: str) -> tuple[str, float, float]:
    normalized = result.lower().strip()
    if normalized not in RESULT_INTERVALS:
        raise ValueError("review result must be one of again, hard, good, easy")

    stability = max(0.5, float(row["stability"]))
    difficulty = min(10.0, max(1.0, float(row["difficulty"])))
    multiplier = RESULT_INTERVALS[normalized]

    if normalized == "again":
        stability = max(0.5, stability * 0.55)
        difficulty = min(10.0, difficulty + 1.0)
    elif normalized == "hard":
        stability = max(1.0, stability * 1.15)
        difficulty = min(10.0, difficulty + 0.4)
    elif normalized == "good":
        stability = max(1.5, stability * 1.9)
        difficulty = max(1.0, difficulty - 0.2)
    else:
        stability = max(2.0, stability * 2.5)
        difficulty = max(1.0, difficulty - 0.5)

    interval_days = max(0.1, stability * multiplier / max(1.0, difficulty / 5.0))
    due = datetime.now(UTC) + timedelta(days=interval_days)
    return due.replace(microsecond=0).isoformat(), round(stability, 3), round(difficulty, 3)


def priority_score(pattern: Row) -> float:
    severity = float(pattern["severity"])
    trigger_count = float(pattern["trigger_count"])
    lapse_count = float(pattern["lapse_count"] if "lapse_count" in pattern.keys() else 0)
    return severity * 1.5 + trigger_count * 0.8 + lapse_count * 1.2 + float(pattern["priority"])
