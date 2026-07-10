from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterator

from .db import Store


REVIEW_RESULTS = frozenset({"again", "hard", "good", "easy"})


@dataclass(frozen=True, slots=True)
class PracticeStart:
    """The durable identity and prompt returned when practice starts."""

    session_id: int | None
    pattern_id: int | None
    prompt: str
    rounds: int

    @property
    def available(self) -> bool:
        return self.session_id is not None and self.pattern_id is not None

    def __iter__(self) -> Iterator[int | str | None]:
        """Keep the former ``pattern_id, prompt = ...`` API working temporarily."""

        yield self.pattern_id
        yield self.prompt


@dataclass(frozen=True, slots=True)
class PracticeCompletion:
    session_id: int
    pattern_id: int
    result: str


def start_practice(store: Store, rounds: int = 4) -> PracticeStart:
    """Create a practice session and return its explicit durable identity."""

    normalized_rounds = min(5, max(3, rounds))
    due = store.due_patterns(limit=1)
    pattern = due[0] if due else first_pattern(store)
    if not pattern:
        return PracticeStart(
            session_id=None,
            pattern_id=None,
            prompt="No review target is available yet. Import and analyze some user English first.",
            rounds=normalized_rounds,
        )

    pattern_id = int(pattern["id"])
    examples = store.events_for_pattern(pattern_id, limit=2)
    prompt = build_prompt(pattern, examples, normalized_rounds)
    session_id = store.add_practice_session(pattern_id, prompt, normalized_rounds)
    return PracticeStart(
        session_id=session_id,
        pattern_id=pattern_id,
        prompt=prompt,
        rounds=normalized_rounds,
    )


def generate_practice(store: Store, rounds: int = 4) -> PracticeStart:
    """Backward-compatible name for :func:`start_practice`."""

    return start_practice(store, rounds=rounds)


def complete_practice(store: Store, session_id: int, result: str) -> PracticeCompletion:
    """Complete one exact practice session, never a guessed "latest" session."""

    if session_id <= 0:
        raise ValueError("session_id must be a positive integer")
    if result not in REVIEW_RESULTS:
        allowed = ", ".join(sorted(REVIEW_RESULTS))
        raise ValueError(f"Invalid practice result: {result!r}; expected one of {allowed}")

    pattern_id = store.complete_practice_session(session_id, result)
    if pattern_id is None:
        raise ValueError(f"Practice session not found: {session_id}")
    return PracticeCompletion(session_id=session_id, pattern_id=int(pattern_id), result=result)


def first_pattern(store: Store) -> Any | None:
    patterns = store.all_patterns(limit=1)
    return patterns[0] if patterns else None


def build_prompt(pattern: Any, examples: list[Any], rounds: int) -> str:
    lines = [
        f"Practice target: {pattern['title']}",
        "",
        f"Rule: {pattern['reusable_rule']}",
        "",
        "Real examples",
        "",
    ]
    if not examples:
        lines.append("No examples are attached yet.")
        lines.append("")
    for event in examples:
        lines.extend([f"User: {event['original_text']}", f"Natural: {event['natural_text']}", ""])

    lines.extend(["Rounds", ""])
    for index in range(1, rounds + 1):
        lines.append(round_prompt(index, str(pattern["issue_type"])))
    lines.append("")
    lines.append("After practice, record the result as again, hard, good, or easy.")
    return "\n".join(lines)


def round_prompt(index: int, issue_type: str) -> str:
    prompts = {
        "tone": "Rewrite this request so it sounds collaborative: I want to know why this code is wrong.",
        "clarity": "Turn this note into a complete question: How to fix the failing test?",
        "collocation": "Write one sentence about a technical issue using the target collocation.",
        "naturalness": "Rewrite this sentence naturally: It works in my local but fails in server.",
        "grammar": "Rewrite one short sentence and keep the grammar pattern correct.",
        "capitalization": "Write one sentence with I as the subject.",
    }
    return f"{index}. {prompts.get(issue_type, 'Rewrite one sentence using the target rule.')}"
