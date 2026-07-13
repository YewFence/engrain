from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict, is_dataclass
import hashlib
import json
import logging
import sys
from threading import Event, Lock, Thread
from time import monotonic
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator

from .analyze import analyze_input
from .config import AppConfig
from .db import SQLAlchemyError, Store
from .exporters import export_daily_review, export_handbook, export_weekly_review
from .llm import LLMAnalyzerError, OpenAIAnalyzerConfig, OpenAIChatAnalyzer
from .loaders import LoaderError, get_loader
from .mcp_contract import contract_json
from .models import AnalysisSpec, InputRecord, utc_now
from .practice import complete_practice, start_practice
from .precheck import PrecheckConfig, Prechecker
from .review import complete_daily_review, prepare_daily_review
from .sanitize import prepare_input
from .scheduler import schedule_review
from .weekly import generate_weekly_review, weekly_stats_json


OPENAI_HEARTBEAT_INTERVAL_SECONDS = 15.0
LOGGER = logging.getLogger("engrain")


class OpenAIStreamActivity:
    def __init__(self, prefix: str):
        self.prefix = prefix
        self.started_at = monotonic()
        self._lock = Lock()
        self._chunk_count = 0
        self._last_chunk_at: float | None = None

    def record(self) -> None:
        received_at = monotonic()
        with self._lock:
            self._chunk_count += 1
            chunk_count = self._chunk_count
            self._last_chunk_at = received_at
        if chunk_count == 1:
            LOGGER.info("%s: first response chunk received after %.1fs", self.prefix, received_at - self.started_at)

    def snapshot(self) -> tuple[int, float | None]:
        with self._lock:
            return self._chunk_count, self._last_chunk_at


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging()
    try:
        config = AppConfig.from_args(
            db_path=args.db,
            export_dir=args.export_dir,
            language_tool_url=args.language_tool_url,
            analyzer=args.analyzer,
            openai_base_url=args.openai_base_url,
            openai_model=args.openai_model,
            openai_timeout_seconds=args.openai_timeout,
            timezone=args.timezone,
        )
        return args.func(args, config)
    except LoaderError as exc:
        print(f"Loader error {exc}", file=sys.stderr)
        return 2
    except SQLAlchemyError as exc:
        print(f"Database error {exc}", file=sys.stderr)
        return 3
    except LLMAnalyzerError as exc:
        print(f"Analyzer error {exc}", file=sys.stderr)
        return 4
    except ValueError as exc:
        print(f"Input error {exc}", file=sys.stderr)
        return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="engrain")
    parser.add_argument("--db", default=None, help="SQLite database path")
    parser.add_argument("--export-dir", default=None, help="Markdown export directory")
    parser.add_argument("--language-tool-url", default=None, help="Optional LanguageTool server URL")
    parser.add_argument("--analyzer", choices=["local", "openai"], default=None, help="Analyzer backend")
    parser.add_argument("--openai-base-url", default=None, help="OpenAI-compatible API base URL")
    parser.add_argument("--openai-model", default=None, help="OpenAI-compatible chat model")
    parser.add_argument("--openai-timeout", type=float, default=None, help="OpenAI request timeout in seconds")
    parser.add_argument("--timezone", default=None, help="IANA timezone for local day and week boundaries")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="Initialize local database")
    init_parser.set_defaults(func=cmd_init)

    import_parser = subparsers.add_parser("import", help="Import local agent logs")
    import_parser.add_argument("--loader", required=True, choices=["codex", "opencode", "claude", "claude-code"])
    import_parser.add_argument("--path", required=True)
    import_parser.set_defaults(func=cmd_import)

    analyze_parser = subparsers.add_parser("analyze", help="Analyze pending inputs")
    analyze_parser.add_argument("--limit", type=int, default=100)
    analyze_parser.set_defaults(func=cmd_analyze)

    review_parser = subparsers.add_parser("review", help="Print daily review")
    review_parser.add_argument("--date", default=None)
    review_parser.add_argument("--limit", type=int, default=3)
    review_parser.add_argument(
        "--complete",
        action="store_true",
        help="Complete this exact review and update FSRS scheduling",
    )
    review_parser.add_argument(
        "--result",
        choices=["again", "hard", "good", "easy"],
        default=None,
        help="FSRS result used with --complete; defaults to good",
    )
    review_parser.set_defaults(func=cmd_review)

    weekly_stats_parser = subparsers.add_parser("weekly-stats", help="Print weekly aggregate stats")
    weekly_stats_parser.add_argument("--week", default=None, help="Any date in the target ISO week")
    weekly_stats_parser.add_argument("--limit", type=int, default=10)
    weekly_stats_parser.set_defaults(func=cmd_weekly_stats)

    weekly_review_parser = subparsers.add_parser("weekly-review", help="Print weekly review")
    weekly_review_parser.add_argument("--week", default=None, help="Any date in the target ISO week")
    weekly_review_parser.add_argument("--limit", type=int, default=5)
    weekly_review_parser.add_argument("--renderer", choices=["auto", "local", "openai"], default="auto")
    weekly_review_parser.set_defaults(func=cmd_weekly_review)

    practice_parser = subparsers.add_parser("practice", help="Generate short practice")
    practice_parser.add_argument("--rounds", type=int, choices=range(3, 6), default=4)
    practice_parser.set_defaults(func=cmd_practice)

    practice_result_parser = subparsers.add_parser(
        "practice-result",
        help="Complete one exact practice session and update its review schedule",
    )
    practice_result_parser.add_argument("--session-id", type=int, required=True)
    practice_result_parser.add_argument(
        "--result",
        choices=["again", "hard", "good", "easy"],
        required=True,
    )
    practice_result_parser.set_defaults(func=cmd_practice_result)

    result_parser = subparsers.add_parser("review-result", help="Record review result")
    result_parser.add_argument("--pattern-id", type=int, required=True)
    result_parser.add_argument("--result", choices=["again", "hard", "good", "easy"], required=True)
    result_parser.set_defaults(func=cmd_review_result)

    export_daily_parser = subparsers.add_parser("export-daily", help="Export daily review Markdown")
    export_daily_parser.add_argument("--date", default=None)
    export_daily_parser.add_argument("--limit", type=int, default=3)
    export_daily_parser.set_defaults(func=cmd_export_daily)

    export_weekly_parser = subparsers.add_parser("export-weekly", help="Export weekly review Markdown")
    export_weekly_parser.add_argument("--week", default=None, help="Any date in the target ISO week")
    export_weekly_parser.add_argument("--limit", type=int, default=5)
    export_weekly_parser.add_argument("--renderer", choices=["auto", "local", "openai"], default="auto")
    export_weekly_parser.set_defaults(func=cmd_export_weekly)

    export_handbook_parser = subparsers.add_parser("export-handbook", help="Export personal expression handbook")
    export_handbook_parser.add_argument("--limit", type=int, default=100)
    export_handbook_parser.set_defaults(func=cmd_export_handbook)

    stats_parser = subparsers.add_parser("stats", help="Print database stats")
    stats_parser.set_defaults(func=cmd_stats)

    check_parser = subparsers.add_parser("check-text", help="Check one text and print structured feedback")
    check_parser.add_argument("text")
    check_parser.add_argument(
        "--save",
        action="store_true",
        help="Store this occurrence in the long-term learning profile",
    )
    check_parser.set_defaults(func=cmd_check_text)

    contract_parser = subparsers.add_parser("mcp-contract", help="Print MCP interface contract")
    contract_parser.set_defaults(func=cmd_mcp_contract)

    return parser


def open_store(config: AppConfig) -> Store:
    store = Store(config.db_path)
    store.init()
    return store


def cmd_init(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        print(f"Initialized database at {config.db_path}")
        return 0
    finally:
        store.close()


def cmd_import(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        loader = get_loader(args.loader)
        raw_records = loader.load(Path(args.path))
        imported = 0
        new_contents = 0
        duplicate = 0
        filtered = 0
        for raw in raw_records:
            prepared = prepare_input(raw)
            if not prepared:
                filtered += 1
                continue
            result = store.ingest_input(prepared)
            if not result.occurrence_created:
                duplicate += 1
            else:
                imported += 1
                new_contents += int(result.content_created)
        print(
            json.dumps(
                {
                    "imported_occurrences": imported,
                    "new_contents": new_contents,
                    "duplicate_sources": duplicate,
                    "filtered": filtered,
                },
                ensure_ascii=False,
            )
        )
        return 0
    finally:
        store.close()


def cmd_analyze(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        prechecker = Prechecker(PrecheckConfig(language_tool_url=config.language_tool_url))
        analyzed = 0
        candidates_count = 0
        events_count = 0
        observations_count = 0
        failed = 0
        spec = analysis_spec(config)
        pending_inputs = store.pending_inputs(limit=args.limit)
        total = len(pending_inputs)
        if total:
            LOGGER.info("Analyzing %d pending input(s) with the %s analyzer", total, config.analyzer)
        else:
            LOGGER.info("No pending inputs to analyze")
        for index, input_row in enumerate(pending_inputs, start=1):
            input_id = int(input_row["id"])
            claim = store.claim_analysis(input_id, spec)
            if not claim.should_execute:
                continue
            prefix = f"[{index}/{total}] input {input_id}"
            started_at = monotonic()
            stream_activity: OpenAIStreamActivity | None = None
            LOGGER.info("%s: analysis started", prefix)
            try:
                issues = prechecker.check(input_row["text"], input_id)
                if config.analyzer == "openai":
                    stream_activity = OpenAIStreamActivity(prefix)
                with analysis_heartbeat(prefix, config, stream_activity=stream_activity):
                    events = analyze_with_config(
                        config,
                        input_row,
                        issues,
                        on_stream_activity=stream_activity.record if stream_activity is not None else None,
                    )
                committed = store.complete_analysis(claim.run_id, input_id, issues, events)
            except Exception as exc:
                store.fail_analysis(claim.run_id, str(exc))
                failed += 1
                LOGGER.error("%s: failed after %.1fs: %s", prefix, monotonic() - started_at, exc)
                raise
            candidates_count += committed.candidate_count
            events_count += committed.event_count
            observations_count += committed.observation_count
            analyzed += 1
            if stream_activity is None:
                LOGGER.info(
                    "%s: completed in %.1fs (candidates=%d, events=%d)",
                    prefix,
                    monotonic() - started_at,
                    committed.candidate_count,
                    committed.event_count,
                )
            else:
                chunk_count, _last_chunk_at = stream_activity.snapshot()
                LOGGER.info(
                    "%s: completed in %.1fs (stream_chunks=%d, candidates=%d, events=%d)",
                    prefix,
                    monotonic() - started_at,
                    chunk_count,
                    committed.candidate_count,
                    committed.event_count,
                )
        print(
            json.dumps(
                {
                    "analyzed_contents": analyzed,
                    "failed": failed,
                    "candidate_issues": candidates_count,
                    "learning_events": events_count,
                    "learning_observations": observations_count,
                },
                ensure_ascii=False,
            )
        )
        return 0
    finally:
        store.close()


def analyze_with_config(
    config: AppConfig,
    input_row: object,
    candidates: list[object],
    *,
    on_stream_activity: Callable[[], None] | None = None,
) -> list[object]:
    if config.analyzer == "local":
        return analyze_input(input_row, candidates)
    if config.analyzer != "openai":
        raise ValueError(f"Unsupported analyzer: {config.analyzer}")
    if not config.openai_api_key:
        raise ValueError("OPENAI_API_KEY is required when using the OpenAI analyzer")
    if not config.openai_model:
        raise ValueError("OPENAI_MODEL or --openai-model is required when using the OpenAI analyzer")
    analyzer = OpenAIChatAnalyzer(
        OpenAIAnalyzerConfig(
            api_key=config.openai_api_key,
            model=config.openai_model,
            base_url=config.openai_base_url,
            timeout_seconds=config.openai_timeout_seconds,
        )
    )
    return analyzer.analyze(input_row, candidates, on_stream_activity=on_stream_activity)


def cmd_review(args: argparse.Namespace, config: AppConfig) -> int:
    if args.result is not None and not args.complete:
        raise ValueError("--result requires --complete")
    store = open_store(config)
    try:
        draft = prepare_daily_review(
            store,
            day=args.date,
            limit=args.limit,
            timezone=config.timezone,
        )
        print(draft.markdown)
        if args.complete:
            result = args.result or "good"
            completion = complete_daily_review(
                store,
                draft,
                result=result,
            )
            print(
                json.dumps(
                    {
                        "completed": True,
                        "pattern_ids": completion.pattern_ids,
                        "observation_ids": completion.event_ids,
                        "result": completion.result,
                        "next_due_by_pattern": dict(completion.next_due_by_pattern),
                    },
                    ensure_ascii=False,
                )
            )
        return 0
    finally:
        store.close()


def cmd_weekly_stats(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        print(
            weekly_stats_json(
                store,
                week=args.week,
                limit=args.limit,
                timezone=config.timezone,
            )
        )
        return 0
    finally:
        store.close()


def cmd_weekly_review(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        print(
            generate_weekly_review(
                store,
                week=args.week,
                limit=args.limit,
                openai_config=weekly_openai_config(args.renderer, config),
                timezone=config.timezone,
            )
        )
        return 0
    finally:
        store.close()


def weekly_openai_config(renderer: str, config: AppConfig) -> OpenAIAnalyzerConfig | None:
    if renderer == "local":
        return None
    should_use_openai = renderer == "openai" or (
        renderer == "auto" and config.analyzer == "openai" and config.openai_api_key and config.openai_model
    )
    if not should_use_openai:
        return None
    if not config.openai_api_key:
        raise ValueError("OPENAI_API_KEY is required when using the OpenAI weekly review renderer")
    if not config.openai_model:
        raise ValueError("OPENAI_MODEL or --openai-model is required when using the OpenAI weekly review renderer")
    return OpenAIAnalyzerConfig(
        api_key=config.openai_api_key,
        model=config.openai_model,
        base_url=config.openai_base_url,
        timeout_seconds=config.openai_timeout_seconds,
    )


@contextmanager
def analysis_heartbeat(
    prefix: str,
    config: AppConfig,
    *,
    stream_activity: OpenAIStreamActivity | None = None,
    interval_seconds: float | None = None,
) -> Iterator[None]:
    if config.analyzer != "openai":
        yield
        return

    interval = interval_seconds if interval_seconds is not None else OPENAI_HEARTBEAT_INTERVAL_SECONDS
    stopped = Event()
    started_at = monotonic()

    def report_waiting() -> None:
        while not stopped.wait(interval):
            elapsed = monotonic() - started_at
            chunk_count, last_chunk_at = stream_activity.snapshot() if stream_activity is not None else (0, None)
            if last_chunk_at is None:
                LOGGER.info(
                    "%s: waiting for the first response chunk after %.1fs (request timeout=%gs)",
                    prefix,
                    elapsed,
                    config.openai_timeout_seconds,
                )
            else:
                LOGGER.info(
                    "%s: response stream active after %.1fs (%d chunks, last chunk %.1fs ago)",
                    prefix,
                    elapsed,
                    chunk_count,
                    monotonic() - last_chunk_at,
                )

    reporter = Thread(target=report_waiting, name="engrain-openai-heartbeat", daemon=True)
    reporter.start()
    try:
        yield
    finally:
        stopped.set()
        reporter.join(timeout=1.0)


def configure_logging() -> None:
    LOGGER.handlers.clear()
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S"))
    LOGGER.addHandler(handler)
    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False


def cmd_practice(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        started = start_practice(store, rounds=args.rounds)
        if started.available:
            print(f"Practice session: {started.session_id}")
            print(f"Pattern: {started.pattern_id}")
            print("")
        print(started.prompt)
        return 0
    finally:
        store.close()


def cmd_practice_result(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        completion = complete_practice(store, args.session_id, args.result)
        print(
            json.dumps(
                {
                    "session_id": completion.session_id,
                    "pattern_id": completion.pattern_id,
                    "result": completion.result,
                },
                ensure_ascii=False,
            )
        )
        return 0
    finally:
        store.close()


def cmd_review_result(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        record_review_result(store, args.pattern_id, args.result)
        print(f"Recorded result {args.result} for pattern {args.pattern_id}")
        return 0
    finally:
        store.close()


def record_review_result(store: Store, pattern_id: int, result: str) -> None:
    row = store.pattern_with_review_state(pattern_id)
    if not row:
        raise ValueError(f"Pattern not found: {pattern_id}")
    update = schedule_review(row, result)
    store.record_review("pattern", pattern_id, result, update)


def cmd_export_daily(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        path = export_daily_review(
            store,
            config.export_dir,
            day=args.date,
            limit=args.limit,
            timezone=config.timezone,
        )
        print(f"Exported {path}")
        return 0
    finally:
        store.close()


def cmd_export_weekly(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        path = export_weekly_review(
            store,
            config.export_dir,
            week=args.week,
            limit=args.limit,
            openai_config=weekly_openai_config(args.renderer, config),
            timezone=config.timezone,
        )
        print(f"Exported {path}")
        return 0
    finally:
        store.close()


def cmd_export_handbook(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        path = export_handbook(store, config.export_dir, limit=args.limit)
        print(f"Exported {path}")
        return 0
    finally:
        store.close()


def cmd_stats(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        print(json.dumps(store.stats(), ensure_ascii=False, indent=2))
        return 0
    finally:
        store.close()


def cmd_check_text(args: argparse.Namespace, config: AppConfig) -> int:
    raw = InputRecord(
        source_type="manual",
        source_id=str(uuid.uuid4()),
        source_path="<manual>",
        created_at=utc_now(),
        session_id="manual",
        text=args.text,
        context_tags=["manual"],
    )
    prepared = prepare_input(raw)
    if not prepared:
        print(
            json.dumps(
                {
                    "stored": False,
                    "reason": "text is empty, generated, or not English-dominant",
                },
                ensure_ascii=False,
            )
        )
        return 1

    prechecker = Prechecker(PrecheckConfig(language_tool_url=config.language_tool_url))
    if not args.save:
        input_row = {
            "id": 0,
            "source_type": prepared.source_type,
            "source_id": prepared.source_id,
            "source_path": prepared.source_path,
            "session_id": prepared.session_id,
            "text": prepared.text,
        }
        issues = prechecker.check(prepared.text, 0)
        events = analyze_with_config(config, input_row, issues)
        print(
            json.dumps(
                {
                    "stored": False,
                    "candidates": [jsonable(issue) for issue in issues],
                    "events": [jsonable(event) for event in events],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    store = open_store(config)
    try:
        ingest = store.ingest_input(prepared)
        row = store.get_input(ingest.content_id)
        if row is None:
            raise ValueError(f"Input not found after ingest: {ingest.content_id}")
        if not row.analyzed:
            spec = analysis_spec(config)
            claim = store.claim_analysis(ingest.content_id, spec)
            if claim.should_execute:
                try:
                    issues = prechecker.check(prepared.text, ingest.content_id)
                    events = analyze_with_config(config, row, issues)
                    store.complete_analysis(
                        claim.run_id,
                        ingest.content_id,
                        issues,
                        events,
                    )
                except Exception as exc:
                    store.fail_analysis(claim.run_id, str(exc))
                    raise
        candidates = store.candidates_for_input(ingest.content_id)
        events = store.learning_events_for_input(ingest.content_id)
        print(
            json.dumps(
                {
                    "stored": True,
                    "content_id": ingest.content_id,
                    "occurrence_id": ingest.occurrence_id,
                    "content_created": ingest.content_created,
                    "occurrence_created": ingest.occurrence_created,
                    "candidates": [jsonable(item) for item in candidates],
                    "events": [jsonable(item) for item in events],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    finally:
        store.close()


def analysis_spec(config: AppConfig) -> AnalysisSpec:
    analyzer_version = "local-rules-v2" if config.analyzer == "local" else "openai-chat-v2"
    model = config.openai_model or ""
    fingerprint_source = "\x1f".join(
        (
            config.analyzer,
            config.language_tool_url or "",
            config.openai_base_url if config.analyzer == "openai" else "",
        )
    )
    fingerprint = hashlib.sha256(fingerprint_source.encode("utf-8")).hexdigest()[:24]
    return AnalysisSpec(
        analyzer=config.analyzer,
        analyzer_version=analyzer_version,
        model=model,
        prompt_version="2026-07-10",
        schema_version="learning-event-v2",
        config_fingerprint=fingerprint,
    )


def jsonable(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    table = getattr(value, "__table__", None)
    if table is not None:
        return {column.name: getattr(value, column.key) for column in table.columns}
    if isinstance(value, dict):
        return dict(value)
    return value


def cmd_mcp_contract(args: argparse.Namespace, config: AppConfig) -> int:
    print(contract_json())
    return 0
