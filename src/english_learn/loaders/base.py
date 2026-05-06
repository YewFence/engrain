from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

from ..models import InputRecord

USER_ROLES = {"user", "human"}
SKIP_ROLES = {"assistant", "model", "system", "developer", "tool", "function", "agent"}
TEXT_EXTENSIONS = {".txt", ".md", ".markdown"}
JSON_EXTENSIONS = {".json", ".jsonl", ".ndjson"}


class LoaderError(RuntimeError):
    pass


@dataclass(slots=True)
class AgentLoader:
    source_type: str

    def load(self, path: Path | str) -> list[InputRecord]:
        root = Path(path).expanduser()
        if not root.exists():
            raise LoaderError(f"path does not exist: {root}")
        records: list[InputRecord] = []
        for file_path in iter_supported_files(root):
            records.extend(self._load_file(file_path))
        return records

    def _load_file(self, path: Path) -> list[InputRecord]:
        if path.suffix.lower() in {".jsonl", ".ndjson"}:
            return self._load_jsonl(path)
        if path.suffix.lower() == ".json":
            return self._load_json(path)
        if path.suffix.lower() in TEXT_EXTENSIONS:
            return self._load_text_log(path)
        return []

    def _load_jsonl(self, path: Path) -> list[InputRecord]:
        records: list[InputRecord] = []
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for index, line in enumerate(handle, start=1):
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    payload = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                records.extend(self._records_from_payload(payload, path, index))
        return records

    def _load_json(self, path: Path) -> list[InputRecord]:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            payload = json.load(handle)
        return self._records_from_payload(payload, path, 0)

    def _load_text_log(self, path: Path) -> list[InputRecord]:
        text = path.read_text(encoding="utf-8", errors="replace")
        records: list[InputRecord] = []
        for index, chunk in enumerate(split_user_text_log(text), start=1):
            records.append(
                InputRecord(
                    source_type=self.source_type,
                    source_id=f"{path.name}:{index}",
                    source_path=str(path),
                    created_at=file_time(path),
                    session_id=path.stem,
                    text=chunk,
                    context_tags=[self.source_type, "text-log"],
                    metadata={"format": "text"},
                )
            )
        return records

    def _records_from_payload(self, payload: Any, path: Path, line_index: int) -> list[InputRecord]:
        nodes = list(find_user_message_nodes(payload))
        records: list[InputRecord] = []
        for index, node in enumerate(nodes, start=1):
            text = extract_text(node)
            if not text:
                continue
            records.append(
                InputRecord(
                    source_type=self.source_type,
                    source_id=source_id(node, path, line_index, index),
                    source_path=str(path),
                    created_at=created_at(node, path),
                    session_id=session_id(node, path),
                    text=text,
                    context_tags=[self.source_type, detected_format(path)],
                    metadata={"line": line_index, "node_index": index},
                )
            )
        return records


def get_loader(name: str) -> AgentLoader:
    normalized = name.strip().lower().replace("_", "-")
    if normalized not in {"codex", "opencode", "claude", "claude-code"}:
        raise LoaderError(f"unsupported loader: {name}")
    source_type = "claude-code" if normalized in {"claude", "claude-code"} else normalized
    return AgentLoader(source_type=source_type)


def iter_supported_files(root: Path) -> Iterable[Path]:
    if root.is_file():
        if root.suffix.lower() in JSON_EXTENSIONS | TEXT_EXTENSIONS:
            yield root
        return
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix.lower() in JSON_EXTENSIONS | TEXT_EXTENSIONS:
            yield path


def find_user_message_nodes(payload: Any) -> Iterable[dict[str, Any]]:
    if isinstance(payload, dict):
        role = normalize_role(extract_role(payload))
        if role in USER_ROLES:
            yield payload
            return
        if role in SKIP_ROLES:
            return
        for value in payload.values():
            yield from find_user_message_nodes(value)
    elif isinstance(payload, list):
        for item in payload:
            yield from find_user_message_nodes(item)


def extract_role(node: dict[str, Any]) -> str | None:
    candidates = [
        node.get("role"),
        node.get("speaker"),
        node.get("type") if node.get("type") in USER_ROLES | SKIP_ROLES else None,
    ]
    author = node.get("author")
    if isinstance(author, dict):
        candidates.append(author.get("role"))
    message = node.get("message")
    if isinstance(message, dict):
        candidates.append(message.get("role"))
        msg_author = message.get("author")
        if isinstance(msg_author, dict):
            candidates.append(msg_author.get("role"))
    for candidate in candidates:
        if isinstance(candidate, str) and candidate:
            return candidate
    return None


def normalize_role(role: str | None) -> str:
    if not role:
        return ""
    role = role.lower().strip()
    mapping = {"human": "user", "ai": "assistant", "bot": "assistant"}
    return mapping.get(role, role)


def extract_text(node: Any) -> str:
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "\n".join(filter(None, (extract_text(item) for item in node))).strip()
    if not isinstance(node, dict):
        return ""

    message = node.get("message")
    if isinstance(message, dict):
        nested = extract_text(message)
        if nested:
            return nested

    content = node.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "\n".join(filter(None, (extract_text(item) for item in content))).strip()

    for key in ("text", "input", "prompt"):
        value = node.get(key)
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, list):
            nested = extract_text(value)
            if nested:
                return nested

    return ""


def split_user_text_log(text: str) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    current_is_user = False
    for line in text.splitlines():
        stripped = line.strip()
        lowered = stripped.lower()
        if lowered.startswith(("user:", "human:", "### user", "## user")):
            if current and current_is_user:
                chunks.append("\n".join(current).strip())
            current = [stripped.split(":", 1)[1].strip() if ":" in stripped else ""]
            current_is_user = True
            continue
        if lowered.startswith(("assistant:", "system:", "developer:", "tool:", "### assistant", "## assistant")):
            if current and current_is_user:
                chunks.append("\n".join(current).strip())
            current = []
            current_is_user = False
            continue
        if current_is_user:
            current.append(line)
    if current and current_is_user:
        chunks.append("\n".join(current).strip())
    return [chunk for chunk in chunks if chunk]


def source_id(node: dict[str, Any], path: Path, line_index: int, index: int) -> str:
    for key in ("id", "uuid", "message_id", "request_id"):
        value = node.get(key)
        if isinstance(value, str) and value:
            return value
    return f"{path.name}:{line_index}:{index}"


def session_id(node: dict[str, Any], path: Path) -> str:
    for key in ("session_id", "sessionId", "conversation_id", "conversationId", "chat_id", "chatId"):
        value = node.get(key)
        if isinstance(value, str) and value:
            return value
    message = node.get("message")
    if isinstance(message, dict):
        nested = session_id(message, path)
        if nested != path.stem:
            return nested
    return path.stem


def created_at(node: dict[str, Any], path: Path) -> str:
    for key in ("created_at", "createdAt", "timestamp", "time", "date"):
        value = node.get(key)
        parsed = parse_time(value)
        if parsed:
            return parsed
    message = node.get("message")
    if isinstance(message, dict):
        parsed = created_at(message, path)
        if parsed:
            return parsed
    return file_time(path)


def parse_time(value: Any) -> str | None:
    if isinstance(value, (int, float)):
        if value > 10_000_000_000:
            value = value / 1000
        return datetime.fromtimestamp(value, UTC).replace(microsecond=0).isoformat()
    if isinstance(value, str) and value:
        text = value.replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(text).astimezone(UTC).replace(microsecond=0).isoformat()
        except ValueError:
            return None
    return None


def file_time(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC).replace(microsecond=0).isoformat()


def detected_format(path: Path) -> str:
    suffix = path.suffix.lower().lstrip(".")
    return suffix or "unknown"
