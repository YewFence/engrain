from __future__ import annotations

from sqlite3 import Row

from .db import Store


def generate_practice(store: Store, rounds: int = 4) -> tuple[int | None, str]:
    rounds = min(5, max(3, rounds))
    due = store.due_patterns(limit=1)
    pattern = due[0] if due else first_pattern(store)
    if not pattern:
        return None, "No review target is available yet. Import and analyze some user English first."

    examples = store.events_for_pattern(int(pattern["id"]), limit=2)
    prompt = build_prompt(pattern, examples, rounds)
    store.add_practice_session(int(pattern["id"]), prompt, rounds)
    return int(pattern["id"]), prompt


def first_pattern(store: Store) -> Row | None:
    patterns = store.all_patterns(limit=1)
    return patterns[0] if patterns else None


def build_prompt(pattern: Row, examples: list[Row], rounds: int) -> str:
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
