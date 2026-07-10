from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Iterator

from fsrs import Card, Rating, Scheduler, State


RESULT_RATINGS = {
    "again": Rating.Again,
    "hard": Rating.Hard,
    "good": Rating.Good,
    "easy": Rating.Easy,
}

FSRS_SCHEDULER_NAME = "fsrs-6"
_SCHEDULER = Scheduler(enable_fuzzing=False)


@dataclass(frozen=True, slots=True)
class ScheduleUpdate:
    due_at: str
    stability: float
    difficulty: float
    fsrs_state: int
    fsrs_step: int | None
    reviewed_at: str

    def __iter__(self) -> Iterator[str | float]:
        """Keep the former three-value unpacking API working temporarily."""

        yield self.due_at
        yield self.stability
        yield self.difficulty


def schedule_review(row: Any, result: str, *, now: datetime | None = None) -> ScheduleUpdate:
    """Schedule one review with the maintained FSRS implementation.

    Pattern importance is intentionally not used as card stability. Importance
    decides which due pattern is selected; FSRS state describes memory only.
    """

    normalized = result.lower().strip()
    try:
        rating = RESULT_RATINGS[normalized]
    except KeyError as exc:
        raise ValueError("review result must be one of again, hard, good, easy") from exc

    reviewed_at = _as_utc(now or datetime.now(UTC))
    card = _card_from_row(row)
    updated, _review_log = _SCHEDULER.review_card(card, rating, reviewed_at)
    return ScheduleUpdate(
        due_at=_as_utc(updated.due).replace(microsecond=0).isoformat(),
        stability=round(float(updated.stability or 0.0), 6),
        difficulty=round(float(updated.difficulty or 0.0), 6),
        fsrs_state=int(updated.state.value),
        fsrs_step=updated.step,
        reviewed_at=reviewed_at.replace(microsecond=0).isoformat(),
    )


def new_card_state(object_id: int, *, now: datetime | None = None) -> dict[str, Any]:
    """Return persistence fields for a new FSRS card."""

    created_at = _as_utc(now or datetime.now(UTC)).replace(microsecond=0)
    card = Card(card_id=object_id, state=State.Learning, due=created_at)
    return {
        "scheduler_name": FSRS_SCHEDULER_NAME,
        "fsrs_state": int(card.state.value),
        "fsrs_step": card.step,
        "stability": float(card.stability or 0.0),
        "difficulty": float(card.difficulty or 0.0),
        "due_at": card.due.isoformat(),
    }


def priority_score(pattern: Any) -> float:
    """Rank already-due patterns without corrupting their memory state."""

    severity = float(pattern["severity"])
    trigger_count = float(pattern["trigger_count"])
    lapse_count = float(pattern["lapse_count"] if "lapse_count" in pattern.keys() else 0)
    return severity * 1.5 + trigger_count * 0.8 + lapse_count * 1.2 + float(pattern["priority"])


def _card_from_row(row: Any) -> Card:
    state_value = int(_row_value(row, "fsrs_state", State.Learning.value) or State.Learning.value)
    step_value = _row_value(row, "fsrs_step", None)
    stability = _optional_positive_float(_row_value(row, "stability", None))
    difficulty = _optional_positive_float(_row_value(row, "difficulty", None))
    due = _parse_datetime(_row_value(row, "due_at", None)) or datetime.now(UTC)
    last_review = _parse_datetime(_row_value(row, "last_reviewed_at", None))
    # Migrated heuristic states used priority as stability. A learning card
    # without an FSRS step has never been scheduled by FSRS, so start clean.
    if state_value == State.Learning.value and step_value is None:
        stability = None
        difficulty = None
        last_review = None
    return Card(
        card_id=int(_row_value(row, "id", _row_value(row, "object_id", 0)) or 0),
        state=State(state_value),
        step=int(step_value) if step_value is not None else None,
        stability=stability,
        difficulty=difficulty,
        due=_as_utc(due),
        last_review=_as_utc(last_review) if last_review else None,
    )


def _row_value(row: Any, key: str, default: Any) -> Any:
    try:
        return row[key]
    except (KeyError, TypeError):
        return getattr(row, key, default)


def _optional_positive_float(value: Any) -> float | None:
    if value is None:
        return None
    number = float(value)
    return number if number > 0 else None


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


__all__ = [
    "FSRS_SCHEDULER_NAME",
    "RESULT_RATINGS",
    "ScheduleUpdate",
    "new_card_state",
    "priority_score",
    "schedule_review",
]
