from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

from ..models import InputRecord

USER_ROLES = {"user", "human"}
SKIP_ROLES = {"assistant", "model", "system", "developer", "tool", "function", "agent"}
TEXT_EXTENSIONS = {".txt", ".md", ".markdown"}
JSON_EXTENSIONS = {".json", ".jsonl", ".ndjson"}
SQLITE_EXTENSIONS = {".db", ".sqlite", ".sqlite3"}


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
        for file_path in iter_supported_files(root, self.source_type):
            records.extend(self._load_file(file_path))
        return records

    def _load_file(self, path: Path) -> list[InputRecord]:
        if self.source_type == "codex" and path.suffix.lower() in {".jsonl", ".ndjson"}:
            codex_records = self._load_codex_jsonl(path)
            if codex_records is not None:
                return codex_records
        if self.source_type == "claude-code" and path.suffix.lower() in {".jsonl", ".ndjson"}:
            claude_records = self._load_claude_jsonl(path)
            if claude_records is not None:
                return claude_records
        if self.source_type == "opencode":
            if path.suffix.lower() in SQLITE_EXTENSIONS or path.name == "opencode.db":
                return self._load_opencode_sqlite(path)
            if path.suffix.lower() == ".json":
                opencode_records = self._load_opencode_json(path)
                if opencode_records is not None:
                    return opencode_records
        if path.suffix.lower() in {".jsonl", ".ndjson"}:
            return self._load_jsonl(path)
        if path.suffix.lower() == ".json":
            return self._load_json(path)
        if path.suffix.lower() in TEXT_EXTENSIONS:
            return self._load_text_log(path)
        return []

    def _load_codex_jsonl(self, path: Path) -> list[InputRecord] | None:
        records: list[InputRecord] = []
        recognized = False
        session = path.stem
        project_dir: str | None = None
        session_created_at = file_time(path)
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for index, line in enumerate(handle, start=1):
                value = parse_json_line(line)
                if not isinstance(value, dict):
                    continue
                value_type = value.get("type")
                if value_type == "session_meta":
                    recognized = True
                    payload = value.get("payload")
                    if isinstance(payload, dict):
                        if is_codex_subagent_source(payload.get("source")):
                            return []
                        session = string_value(payload.get("id")) or session
                        project_dir = string_value(payload.get("cwd")) or project_dir
                        session_created_at = (
                            parse_time(payload.get("timestamp"))
                            or parse_time(value.get("timestamp"))
                            or session_created_at
                        )
                    continue
                if value_type != "response_item":
                    continue
                recognized = True
                payload = value.get("payload")
                if not isinstance(payload, dict):
                    continue
                if payload.get("type") != "message" or normalize_role(string_value(payload.get("role"))) != "user":
                    continue
                text = extract_user_authored_text(payload.get("content"))
                if not text or is_injected_user_text(text):
                    continue
                records.append(
                    InputRecord(
                        source_type=self.source_type,
                        source_id=provider_source_id(payload, value, path, index, len(records) + 1),
                        source_path=str(path),
                        created_at=parse_time(value.get("timestamp"))
                        or parse_time(payload.get("timestamp"))
                        or session_created_at,
                        session_id=session,
                        text=text,
                        context_tags=[self.source_type, "jsonl"],
                        metadata={
                            "line": index,
                            "node_index": len(records) + 1,
                            "format": "codex-jsonl",
                            "project_dir": project_dir,
                        },
                    )
                )
        return records if recognized else None

    def _load_claude_jsonl(self, path: Path) -> list[InputRecord] | None:
        if path.name.startswith("agent-"):
            return []
        records: list[InputRecord] = []
        recognized = False
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for index, line in enumerate(handle, start=1):
                value = parse_json_line(line)
                if not isinstance(value, dict):
                    continue
                if "message" not in value and "sessionId" not in value and "cwd" not in value:
                    continue
                recognized = True
                if value.get("isMeta") is True:
                    continue
                message = value.get("message")
                if not isinstance(message, dict):
                    continue
                if normalize_role(string_value(message.get("role"))) != "user":
                    continue
                if is_tool_result_only(message.get("content")):
                    continue
                text = extract_user_authored_text(message.get("content"))
                if not text or is_injected_user_text(text):
                    continue
                records.append(
                    InputRecord(
                        source_type=self.source_type,
                        source_id=provider_source_id(message, value, path, index, len(records) + 1),
                        source_path=str(path),
                        created_at=parse_time(value.get("timestamp")) or file_time(path),
                        session_id=string_value(value.get("sessionId")) or path.stem,
                        text=text,
                        context_tags=[self.source_type, "jsonl"],
                        metadata={
                            "line": index,
                            "node_index": len(records) + 1,
                            "format": "claude-jsonl",
                            "project_dir": string_value(value.get("cwd")),
                        },
                    )
                )
        return records if recognized else None

    def _load_opencode_json(self, path: Path) -> list[InputRecord] | None:
        value = read_json_file(path)
        if not isinstance(value, dict):
            return None
        role = normalize_role(string_value(value.get("role")))
        if not role:
            return None
        if role != "user":
            return []

        message_id = string_value(value.get("id")) or path.stem
        session = (
            string_value(value.get("sessionID"))
            or string_value(value.get("sessionId"))
            or string_value(value.get("session_id"))
            or path.parent.name
        )
        storage = opencode_storage_root_from_message_file(path)
        text = collect_opencode_parts_text(storage, message_id)
        if not text:
            text = extract_user_authored_text(value.get("content") or value.get("text"))
        if not text or is_injected_user_text(text):
            return []

        return [
            InputRecord(
                source_type=self.source_type,
                source_id=message_id,
                source_path=str(path),
                created_at=opencode_created_at(value, path),
                session_id=session,
                text=text,
                context_tags=[self.source_type, "json"],
                metadata={
                    "format": "opencode-json",
                    "message_id": message_id,
                    "storage_root": str(storage) if storage else None,
                },
            )
        ]

    def _load_opencode_sqlite(self, path: Path) -> list[InputRecord]:
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
        except sqlite3.Error:
            return []
        try:
            if not has_tables(conn, {"message", "part"}):
                return []
            return load_opencode_sqlite_records(conn, path, self.source_type)
        finally:
            conn.close()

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
            if is_tool_result_only_user_node(node):
                continue
            text = extract_text(node)
            if not text:
                continue
            if is_injected_user_text(text):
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


def iter_supported_files(root: Path, source_type: str = "") -> Iterable[Path]:
    extensions = JSON_EXTENSIONS | TEXT_EXTENSIONS
    if source_type == "opencode":
        extensions = extensions | SQLITE_EXTENSIONS
    if root.is_file():
        if root.suffix.lower() in extensions or (source_type == "opencode" and root.name == "opencode.db"):
            yield root
        return
    for path in sorted(root.rglob("*")):
        if path.is_file() and (
            path.suffix.lower() in extensions or (source_type == "opencode" and path.name == "opencode.db")
        ):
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


def parse_json_line(line: str) -> Any:
    stripped = line.strip()
    if not stripped:
        return None
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return None


def read_json_file(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None


def string_value(value: Any) -> str | None:
    if isinstance(value, str) and value:
        return value
    return None


def provider_source_id(
    message: dict[str, Any],
    outer: dict[str, Any],
    path: Path,
    line_index: int,
    index: int,
) -> str:
    for node in (message, outer):
        for key in ("id", "uuid", "message_id", "messageId", "request_id", "call_id"):
            value = node.get(key)
            if isinstance(value, str) and value:
                return value
    return f"{path.name}:{line_index}:{index}"


def is_codex_subagent_source(source: Any) -> bool:
    return isinstance(source, dict) and "subagent" in source


def is_injected_user_text(text: str) -> bool:
    stripped = text.strip()
    lowered = stripped.lower()
    return (
        stripped.startswith("# AGENTS.md")
        or stripped.startswith("<environment_context>")
        or stripped.startswith("<permissions instructions>")
        or stripped.startswith("<collaboration_mode>")
        or stripped.startswith("<skills_instructions>")
        or stripped.startswith("<local-command-caveat>")
        or stripped.startswith("<command-name>")
        or lowered.startswith("agents.md instructions for ")
        or "<local-command-caveat>" in stripped
    )


def is_tool_result_only_user_node(node: dict[str, Any]) -> bool:
    message = node.get("message")
    if isinstance(message, dict):
        return is_tool_result_only(message.get("content"))
    return is_tool_result_only(node.get("content"))


def is_tool_result_only(content: Any) -> bool:
    if not isinstance(content, list) or not content:
        return False
    return all(isinstance(item, dict) and item.get("type") == "tool_result" for item in content)


def extract_user_authored_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
                continue
            if not isinstance(item, dict):
                continue
            item_type = item.get("type")
            if item_type in {"tool_result", "tool_use", "function_call", "function_call_output", "tool"}:
                continue
            for key in ("text", "input_text", "content"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    parts.append(value.strip())
                    break
        return "\n".join(parts).strip()
    if isinstance(content, dict):
        for key in ("text", "input_text", "content"):
            value = content.get(key)
            if isinstance(value, str):
                return value.strip()
    return ""


def opencode_storage_root_from_message_file(path: Path) -> Path | None:
    parent = path.parent
    if parent.parent.name == "message":
        return parent.parent.parent
    return None


def opencode_created_at(value: dict[str, Any], path: Path) -> str:
    time_value = value.get("time")
    if isinstance(time_value, dict):
        parsed = parse_time(time_value.get("created")) or parse_time(time_value.get("updated"))
        if parsed:
            return parsed
    return parse_time(value.get("time_created")) or parse_time(value.get("created_at")) or file_time(path)


def collect_opencode_parts_text(storage: Path | None, message_id: str) -> str:
    if storage is None:
        return ""
    part_dir = storage / "part" / message_id
    if not part_dir.is_dir():
        return ""
    texts: list[str] = []
    for part_path in sorted(part_dir.rglob("*.json")):
        value = read_json_file(part_path)
        if not isinstance(value, dict):
            continue
        text = opencode_part_text(value)
        if text:
            texts.append(text)
    return "\n".join(texts).strip()


def opencode_part_text(value: dict[str, Any]) -> str:
    if value.get("type") == "text":
        return string_value(value.get("text")) or ""
    return ""


def has_tables(conn: sqlite3.Connection, table_names: set[str]) -> bool:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    existing = {str(row["name"]) for row in rows}
    return table_names.issubset(existing)


def load_opencode_sqlite_records(conn: sqlite3.Connection, path: Path, source_type: str) -> list[InputRecord]:
    try:
        message_rows = conn.execute(
            "SELECT id, session_id, time_created, data FROM message ORDER BY time_created ASC"
        ).fetchall()
        part_rows = conn.execute(
            "SELECT message_id, time_created, data FROM part ORDER BY time_created ASC"
        ).fetchall()
    except sqlite3.Error:
        return []

    parts_by_message: dict[str, list[str]] = {}
    for row in part_rows:
        value = parse_json_line(row["data"])
        if not isinstance(value, dict):
            continue
        text = opencode_part_text(value)
        if text:
            parts_by_message.setdefault(str(row["message_id"]), []).append(text)

    records: list[InputRecord] = []
    for row in message_rows:
        message = parse_json_line(row["data"])
        if not isinstance(message, dict):
            continue
        if normalize_role(string_value(message.get("role"))) != "user":
            continue
        message_id = str(row["id"])
        text = "\n".join(parts_by_message.get(message_id, [])).strip()
        if not text or is_injected_user_text(text):
            continue
        session = str(row["session_id"])
        records.append(
            InputRecord(
                source_type=source_type,
                source_id=message_id,
                source_path=f"sqlite:{path}:{session}:{message_id}",
                created_at=parse_time(row["time_created"]) or file_time(path),
                session_id=session,
                text=text,
                context_tags=[source_type, "sqlite"],
                metadata={"format": "opencode-sqlite", "db_path": str(path), "message_id": message_id},
            )
        )
    return records
