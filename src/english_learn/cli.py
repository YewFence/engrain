from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .analyze import analyze_input
from .config import AppConfig
from .db import SQLAlchemyError, Store
from .exporters import export_daily_review, export_handbook, export_weekly_review
from .llm import LLMAnalyzerError, OpenAIAnalyzerConfig, OpenAIChatAnalyzer
from .loaders import LoaderError, get_loader
from .mcp_contract import contract_json
from .models import InputRecord, utc_now
from .practice import generate_practice
from .precheck import PrecheckConfig, Prechecker
from .review import generate_daily_review
from .sanitize import content_hash, prepare_input
from .scheduler import schedule_review
from .weekly import generate_weekly_review, weekly_stats_json


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config = AppConfig.from_args(
        args.db,
        args.export_dir,
        args.language_tool_url,
        args.analyzer,
        args.openai_base_url,
        args.openai_model,
        args.openai_timeout,
    )

    try:
        return args.func(args, config)
    except LoaderError as exc:
        print(f"Loader error {exc}", file=sys.stderr)
        return 2
    except SQLAlchemyError as exc:
        print(f"Database error {exc}", file=sys.stderr)
        return 3
    except (LLMAnalyzerError, ValueError) as exc:
        print(f"Analyzer error {exc}", file=sys.stderr)
        return 4


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="english-learn")
    parser.add_argument("--db", default=None, help="SQLite database path")
    parser.add_argument("--export-dir", default=None, help="Markdown export directory")
    parser.add_argument("--language-tool-url", default=None, help="Optional LanguageTool server URL")
    parser.add_argument("--analyzer", choices=["local", "openai"], default=None, help="Analyzer backend")
    parser.add_argument("--openai-base-url", default=None, help="OpenAI-compatible API base URL")
    parser.add_argument("--openai-model", default=None, help="OpenAI-compatible chat model")
    parser.add_argument("--openai-timeout", type=float, default=None, help="OpenAI request timeout in seconds")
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
    practice_parser.add_argument("--rounds", type=int, default=4)
    practice_parser.add_argument("--result", choices=["again", "hard", "good", "easy"], default=None)
    practice_parser.set_defaults(func=cmd_practice)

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

    check_parser = subparsers.add_parser("check-text", help="Check one text and store it as manual input")
    check_parser.add_argument("text")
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
        duplicate = 0
        filtered = 0
        for raw in raw_records:
            prepared = prepare_input(raw)
            if not prepared:
                filtered += 1
                continue
            if store.add_input(prepared) is None:
                duplicate += 1
            else:
                imported += 1
        print(json.dumps({"imported": imported, "duplicate": duplicate, "filtered": filtered}, ensure_ascii=False))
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
        for input_row in store.pending_inputs(limit=args.limit):
            issues = prechecker.check(input_row["text"], int(input_row["id"]))
            candidates_count += store.add_candidates(issues)
            candidates = store.candidates_for_input(int(input_row["id"]))
            events = analyze_with_config(config, input_row, candidates)
            for event in events:
                store.add_learning_event(event)
                events_count += 1
            store.mark_input_analyzed(int(input_row["id"]))
            analyzed += 1
        print(json.dumps({"analyzed": analyzed, "candidate_issues": candidates_count, "learning_events": events_count}, ensure_ascii=False))
        return 0
    finally:
        store.close()


def analyze_with_config(config: AppConfig, input_row: object, candidates: list[object]) -> list[object]:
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
    return analyzer.analyze(input_row, candidates)


def cmd_review(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        print(generate_daily_review(store, day=args.date, limit=args.limit, cooldown_days=config.review_cooldown_days))
        return 0
    finally:
        store.close()


def cmd_weekly_stats(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        print(weekly_stats_json(store, week=args.week, limit=args.limit))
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


def cmd_practice(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        pattern_id, prompt = generate_practice(store, rounds=args.rounds)
        print(prompt)
        if pattern_id and args.result:
            record_review_result(store, pattern_id, args.result)
            store.record_latest_practice_result(pattern_id, args.result)
            print(f"Recorded result {args.result} for pattern {pattern_id}")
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
    next_due, stability, difficulty = schedule_review(row, result)
    store.record_review("pattern", pattern_id, result, next_due, stability, difficulty)


def cmd_export_daily(args: argparse.Namespace, config: AppConfig) -> int:
    store = open_store(config)
    try:
        path = export_daily_review(store, config.export_dir, day=args.date, limit=args.limit)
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
    store = open_store(config)
    try:
        raw = InputRecord(
            source_type="manual",
            source_id=content_hash(args.text),
            source_path="<manual>",
            created_at=utc_now(),
            session_id="manual",
            text=args.text,
            context_tags=["manual"],
        )
        prepared = prepare_input(raw)
        if not prepared:
            print(json.dumps({"stored": False, "reason": "text is empty, generated, or not English-dominant"}, ensure_ascii=False))
            return 1
        input_id = store.add_input(prepared)
        if input_id is None:
            print(json.dumps({"stored": False, "reason": "duplicate"}, ensure_ascii=False))
            return 0
        row = store.get_input(input_id)
        prechecker = Prechecker(PrecheckConfig(language_tool_url=config.language_tool_url))
        issues = prechecker.check(prepared.text, input_id)
        store.add_candidates(issues)
        events = analyze_with_config(config, row, store.candidates_for_input(input_id)) if row else []
        event_ids = [store.add_learning_event(event) for event in events]
        store.mark_input_analyzed(input_id)
        print(json.dumps({"stored": True, "input_id": input_id, "event_ids": event_ids}, ensure_ascii=False))
        return 0
    finally:
        store.close()


def cmd_mcp_contract(args: argparse.Namespace, config: AppConfig) -> int:
    print(contract_json())
    return 0
