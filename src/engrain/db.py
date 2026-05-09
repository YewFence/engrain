from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from .models import CandidateIssue, LearningEvent, utc_now
from .orm import (
    Base,
    CandidateIssueModel,
    ErrorPatternModel,
    InputModel,
    LearningEventModel,
    PracticeSessionModel,
    ReviewHistoryModel,
    ReviewStateModel,
    RowView,
)


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(sqlite_url(self.path), future=True)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False, future=True)
        self.session = self.session_factory()

    def close(self) -> None:
        self.session.close()
        self.engine.dispose()

    def init(self) -> None:
        run_migrations(self.path)

    def add_input(self, record: Any) -> int | None:
        row = InputModel(
            source_type=record.source_type,
            source_id=record.source_id,
            source_path=record.source_path,
            created_at=record.created_at,
            session_id=record.session_id,
            text=record.text,
            context_tags=list(record.context_tags),
            desensitized=bool(record.desensitized),
            analyzed=bool(record.analyzed),
            content_hash=record.content_hash,
            extra=dict(record.metadata),
        )
        self.session.add(row)
        try:
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            self.merge_duplicate_source(record)
            return None
        return int(row.id)

    def merge_duplicate_source(self, record: Any) -> None:
        row = self.session.scalar(select(InputModel).where(InputModel.content_hash == record.content_hash))
        if not row:
            return
        metadata = dict(row.extra or {})
        duplicate_sources = metadata.get("duplicate_sources")
        if not isinstance(duplicate_sources, list):
            duplicate_sources = []
        summary = record.source_summary() if hasattr(record, "source_summary") else f"{record.source_type}:{record.source_id}"
        if summary not in duplicate_sources:
            duplicate_sources.append(summary)
        metadata["duplicate_sources"] = duplicate_sources
        metadata["source_count"] = 1 + len(duplicate_sources)
        row.extra = metadata
        self.session.commit()

    def get_input(self, input_id: int) -> InputModel | None:
        return self.session.get(InputModel, input_id)

    def pending_inputs(self, limit: int = 100) -> list[InputModel]:
        return list(
            self.session.scalars(
                select(InputModel)
                .where(InputModel.analyzed.is_(False))
                .order_by(InputModel.created_at.asc(), InputModel.id.asc())
                .limit(limit)
            )
        )

    def mark_input_analyzed(self, input_id: int) -> None:
        row = self.session.get(InputModel, input_id)
        if row:
            row.analyzed = True
            self.session.commit()

    def add_candidates(self, issues: Iterable[CandidateIssue]) -> int:
        count = 0
        for issue in issues:
            self.session.add(
                CandidateIssueModel(
                    input_id=issue.input_id,
                    rule_id=issue.rule_id,
                    category=issue.category,
                    message=issue.message,
                    offset=issue.offset,
                    length=issue.length,
                    replacements=list(issue.replacements),
                    confidence=issue.confidence,
                    raw_payload=dict(issue.raw_payload),
                )
            )
            count += 1
        self.session.commit()
        return count

    def candidates_for_input(self, input_id: int) -> list[CandidateIssueModel]:
        return list(
            self.session.scalars(
                select(CandidateIssueModel)
                .where(CandidateIssueModel.input_id == input_id)
                .order_by(CandidateIssueModel.confidence.desc(), CandidateIssueModel.id.asc())
            )
        )

    def add_learning_event(self, event: LearningEvent) -> int:
        pattern_id = self.upsert_pattern(event)
        row = LearningEventModel(
            input_id=event.input_id,
            pattern_id=pattern_id,
            original_text=event.original_text,
            natural_text=event.natural_text,
            issue_type=event.issue_type,
            explanation=event.explanation,
            reusable_rule=event.reusable_rule,
            similar_expressions=list(event.similar_expressions),
            practice_type=event.practice_type,
            severity=event.severity,
            review_priority=event.review_priority,
            output_markdown=event.output_markdown,
            output_anki=event.output_anki,
            source_summary=event.source_summary,
            generated_by=event.generated_by,
            ignored=event.ignored,
        )
        self.session.add(row)
        self.session.commit()
        pattern = self.session.get(ErrorPatternModel, pattern_id)
        if pattern and pattern.example_event_id is None:
            pattern.example_event_id = int(row.id)
            self.session.commit()
        self.ensure_review_state("pattern", pattern_id, event.review_priority)
        return int(row.id)

    def upsert_pattern(self, event: LearningEvent) -> int:
        signature = pattern_signature(event.issue_type, event.reusable_rule)
        now = utc_now()
        row = self.session.scalar(select(ErrorPatternModel).where(ErrorPatternModel.signature == signature))
        if row:
            row.trigger_count += 1
            row.priority = max(float(row.priority), event.review_priority) + 0.1
            row.severity = max(int(row.severity), event.severity)
            row.last_triggered_at = now
            row.updated_at = now
            self.session.commit()
            return int(row.id)

        row = ErrorPatternModel(
            signature=signature,
            title=event.reusable_rule[:96],
            issue_type=event.issue_type,
            reusable_rule=event.reusable_rule,
            severity=event.severity,
            priority=event.review_priority,
            trigger_count=1,
            last_triggered_at=now,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        self.session.commit()
        return int(row.id)

    def ensure_review_state(self, object_type: str, object_id: int, priority: float = 1.0) -> None:
        existing = self.session.scalar(
            select(ReviewStateModel).where(
                ReviewStateModel.object_type == object_type,
                ReviewStateModel.object_id == object_id,
            )
        )
        if existing:
            return
        self.session.add(
            ReviewStateModel(
                object_type=object_type,
                object_id=object_id,
                stability=max(1.0, priority),
                difficulty=5.0,
                due_at=utc_now(),
                lapse_count=0,
            )
        )
        self.session.commit()

    def due_patterns(self, limit: int = 20) -> list[RowView]:
        now = utc_now()
        statement = (
            select(ErrorPatternModel, ReviewStateModel)
            .join(
                ReviewStateModel,
                (ReviewStateModel.object_type == "pattern") & (ReviewStateModel.object_id == ErrorPatternModel.id),
            )
            .where(
                ReviewStateModel.due_at <= now,
                (ErrorPatternModel.cooldown_until.is_(None)) | (ErrorPatternModel.cooldown_until <= now),
            )
            .order_by(
                ErrorPatternModel.priority.desc(),
                ErrorPatternModel.trigger_count.desc(),
                ReviewStateModel.lapse_count.desc(),
            )
            .limit(limit)
        )
        return [pattern_review_view(pattern, state) for pattern, state in self.session.execute(statement).all()]

    def pattern_with_review_state(self, pattern_id: int) -> RowView | None:
        statement = (
            select(ErrorPatternModel, ReviewStateModel)
            .join(
                ReviewStateModel,
                (ReviewStateModel.object_type == "pattern") & (ReviewStateModel.object_id == ErrorPatternModel.id),
            )
            .where(ErrorPatternModel.id == pattern_id)
        )
        row = self.session.execute(statement).first()
        if not row:
            return None
        pattern, state = row
        return pattern_review_view(pattern, state)

    def top_patterns_for_review(self, day_prefix: str | None = None, limit: int = 3) -> list[RowView]:
        now = utc_now()
        statement = (
            select(
                ErrorPatternModel,
                func.count(LearningEventModel.id).label("event_count"),
                func.group_concat(LearningEventModel.id).label("event_ids"),
            )
            .join(LearningEventModel, LearningEventModel.pattern_id == ErrorPatternModel.id)
            .where(
                LearningEventModel.ignored.is_(False),
                (ErrorPatternModel.cooldown_until.is_(None)) | (ErrorPatternModel.cooldown_until <= now),
            )
            .group_by(ErrorPatternModel.id)
            .order_by(
                ErrorPatternModel.priority.desc(),
                ErrorPatternModel.trigger_count.desc(),
                ErrorPatternModel.last_triggered_at.desc(),
            )
            .limit(limit)
        )
        if day_prefix:
            statement = statement.where(LearningEventModel.created_at.startswith(day_prefix))
        return [
            pattern_view(pattern, event_count=int(event_count or 0), event_ids=event_ids)
            for pattern, event_count, event_ids in self.session.execute(statement).all()
        ]

    def events_for_pattern(self, pattern_id: int, limit: int = 3) -> list[RowView]:
        statement = (
            select(LearningEventModel, InputModel)
            .join(InputModel, InputModel.id == LearningEventModel.input_id)
            .where(LearningEventModel.pattern_id == pattern_id, LearningEventModel.ignored.is_(False))
            .order_by(LearningEventModel.created_at.desc())
            .limit(limit)
        )
        return [event_input_view(event, input_row) for event, input_row in self.session.execute(statement).all()]

    def events_for_pattern_between(self, pattern_id: int, start_date: str, end_date: str, limit: int = 3) -> list[RowView]:
        statement = (
            select(LearningEventModel, InputModel)
            .join(InputModel, InputModel.id == LearningEventModel.input_id)
            .where(
                LearningEventModel.pattern_id == pattern_id,
                LearningEventModel.ignored.is_(False),
                LearningEventModel.created_at >= start_date,
                LearningEventModel.created_at < end_date,
            )
            .order_by(LearningEventModel.created_at.desc())
            .limit(limit)
        )
        return [event_input_view(event, input_row) for event, input_row in self.session.execute(statement).all()]

    def mark_pattern_events_reviewed(self, pattern_id: int) -> None:
        rows = list(
            self.session.scalars(
                select(LearningEventModel).where(
                    LearningEventModel.pattern_id == pattern_id,
                    LearningEventModel.ignored.is_(False),
                )
            )
        )
        for row in rows:
            row.reviewed_in_daily = True
        if rows:
            self.session.commit()

    def all_patterns(self, limit: int = 100) -> list[ErrorPatternModel]:
        return list(
            self.session.scalars(
                select(ErrorPatternModel)
                .order_by(
                    ErrorPatternModel.priority.desc(),
                    ErrorPatternModel.trigger_count.desc(),
                    ErrorPatternModel.last_triggered_at.desc(),
                )
                .limit(limit)
            )
        )

    def patterns_by_ids(self, pattern_ids: list[int]) -> dict[int, RowView]:
        if not pattern_ids:
            return {}
        rows = list(
            self.session.scalars(
                select(ErrorPatternModel).where(ErrorPatternModel.id.in_(pattern_ids))
            )
        )
        return {int(row.id): model_view(row) for row in rows}

    def pattern_stats_between(self, start_date: str, end_date: str, limit: int = 100) -> list[RowView]:
        statement = (
            select(
                ErrorPatternModel,
                func.count(LearningEventModel.id).label("event_count"),
                func.min(LearningEventModel.created_at).label("first_event_at"),
                func.max(LearningEventModel.created_at).label("last_event_at"),
            )
            .join(LearningEventModel, LearningEventModel.pattern_id == ErrorPatternModel.id)
            .where(
                LearningEventModel.ignored.is_(False),
                LearningEventModel.created_at >= start_date,
                LearningEventModel.created_at < end_date,
            )
            .group_by(ErrorPatternModel.id)
            .order_by(
                func.count(LearningEventModel.id).desc(),
                ErrorPatternModel.priority.desc(),
                ErrorPatternModel.trigger_count.desc(),
            )
            .limit(limit)
        )
        return [
            pattern_view(
                pattern,
                event_count=int(event_count or 0),
                first_event_at=first_event_at,
                last_event_at=last_event_at,
            )
            for pattern, event_count, first_event_at, last_event_at in self.session.execute(statement).all()
        ]

    def review_counts_between(self, start_date: str, end_date: str) -> dict[int, dict[str, int]]:
        statement = (
            select(
                ReviewHistoryModel.object_id,
                ReviewHistoryModel.result,
                func.count(ReviewHistoryModel.id).label("result_count"),
            )
            .where(
                ReviewHistoryModel.object_type == "pattern",
                ReviewHistoryModel.reviewed_at >= start_date,
                ReviewHistoryModel.reviewed_at < end_date,
            )
            .group_by(ReviewHistoryModel.object_id, ReviewHistoryModel.result)
        )
        counts: dict[int, dict[str, int]] = {}
        for object_id, result, result_count in self.session.execute(statement).all():
            pattern_counts = counts.setdefault(
                int(object_id),
                {"again": 0, "hard": 0, "good": 0, "easy": 0},
            )
            pattern_counts[str(result)] = int(result_count or 0)
        return counts

    def set_pattern_cooldown(self, pattern_id: int, cooldown_until: str) -> None:
        row = self.session.get(ErrorPatternModel, pattern_id)
        if row:
            row.cooldown_until = cooldown_until
            row.updated_at = utc_now()
            self.session.commit()

    def record_review(self, object_type: str, object_id: int, result: str, next_due: str, stability: float, difficulty: float) -> None:
        now = utc_now()
        row = self.session.scalar(
            select(ReviewStateModel).where(
                ReviewStateModel.object_type == object_type,
                ReviewStateModel.object_id == object_id,
            )
        )
        if row:
            row.due_at = next_due
            row.stability = stability
            row.difficulty = difficulty
            row.last_reviewed_at = now
            row.last_result = result
            row.lapse_count += 1 if result == "again" else 0
        self.session.add(
            ReviewHistoryModel(
                object_type=object_type,
                object_id=object_id,
                result=result,
                reviewed_at=now,
                next_due=next_due,
            )
        )
        self.session.commit()

    def add_practice_session(self, pattern_id: int, prompt: str, rounds: int, result: str | None = None) -> int:
        row = PracticeSessionModel(pattern_id=pattern_id, prompt=prompt, rounds=rounds, result=result)
        self.session.add(row)
        self.session.commit()
        return int(row.id)

    def record_latest_practice_result(self, pattern_id: int, result: str) -> bool:
        row = self.session.scalar(
            select(PracticeSessionModel)
            .where(PracticeSessionModel.pattern_id == pattern_id)
            .order_by(PracticeSessionModel.id.desc())
            .limit(1)
        )
        if not row:
            return False
        row.result = result
        self.session.commit()
        return True

    def latest_practice_session(self, pattern_id: int) -> PracticeSessionModel | None:
        return self.session.scalar(
            select(PracticeSessionModel)
            .where(PracticeSessionModel.pattern_id == pattern_id)
            .order_by(PracticeSessionModel.id.desc())
            .limit(1)
        )

    def stats(self) -> dict[str, int]:
        return {
            "inputs": count_rows(self.session, InputModel),
            "pending_inputs": int(
                self.session.scalar(select(func.count()).select_from(InputModel).where(InputModel.analyzed.is_(False))) or 0
            ),
            "candidate_issues": count_rows(self.session, CandidateIssueModel),
            "learning_events": count_rows(self.session, LearningEventModel),
            "error_patterns": count_rows(self.session, ErrorPatternModel),
        }


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.expanduser().resolve()}"


def run_migrations(path: Path) -> None:
    config = alembic_config(path)
    command.upgrade(config, "head")


def alembic_config(path: Path) -> Config:
    package_dir = Path(__file__).resolve().parent
    config = Config()
    config.set_main_option("script_location", str(package_dir / "migrations"))
    config.set_main_option("sqlalchemy.url", sqlite_url(path))
    return config


@event.listens_for(Engine, "connect")
def enable_sqlite_foreign_keys(dbapi_connection: Any, connection_record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def count_rows(session: Session, model: type[Base]) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def pattern_signature(issue_type: str, reusable_rule: str) -> str:
    normalized = " ".join(reusable_rule.lower().strip().split())
    return f"{issue_type.lower().strip()}::{normalized}"


def model_view(model: Any) -> RowView:
    return RowView({column.name: getattr(model, column.key) for column in model.__table__.columns})


def pattern_view(pattern: ErrorPatternModel, **extra: Any) -> RowView:
    view = model_view(pattern)
    view.update(extra)
    return view


def pattern_review_view(pattern: ErrorPatternModel, state: ReviewStateModel) -> RowView:
    view = pattern_view(pattern)
    view.update(
        {
            "stability": state.stability,
            "difficulty": state.difficulty,
            "due_at": state.due_at,
            "lapse_count": state.lapse_count,
        }
    )
    return view


def event_input_view(event: LearningEventModel, input_row: InputModel) -> RowView:
    view = model_view(event)
    view.update(
        {
            "source_type": input_row.source_type,
            "source_id": input_row.source_id,
            "source_path": input_row.source_path,
            "session_id": input_row.session_id,
        }
    )
    return view


__all__ = ["SQLAlchemyError", "Store", "pattern_signature"]
