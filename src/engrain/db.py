from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

from alembic import command
from alembic.config import Config
from sqlalchemy import case, create_engine, delete, event, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from .models import AnalysisSpec, CandidateIssue, LearningEvent, utc_now
from .orm import (
    AnalysisRunModel,
    Base,
    CandidateIssueModel,
    ErrorPatternModel,
    InputModel,
    LearningEventModel,
    LearningObservationModel,
    PracticeSessionModel,
    ReviewHistoryModel,
    ReviewStateModel,
    RowView,
    SourceOccurrenceModel,
)
from .pattern_keys import provisional_pattern_key
from .privacy import ensure_private_directory, ensure_private_file, public_source_summary
from .sanitize import content_hash, legacy_content_hash
from .scheduler import ScheduleUpdate, new_card_state, schedule_review


@dataclass(frozen=True, slots=True)
class IngestResult:
    content_id: int
    occurrence_id: int
    content_created: bool
    occurrence_created: bool


@dataclass(frozen=True, slots=True)
class AnalysisClaim:
    run_id: int
    should_execute: bool
    status: str


@dataclass(frozen=True, slots=True)
class AnalysisCommitResult:
    candidate_count: int
    event_count: int
    observation_count: int


@dataclass(frozen=True, slots=True)
class DailyReviewScheduleResult:
    pattern_id: int
    result: str
    next_due: str


@dataclass(frozen=True, slots=True)
class DailyReviewCommitResult:
    observation_ids: tuple[int, ...]
    schedules: tuple[DailyReviewScheduleResult, ...]


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        ensure_private_directory(self.path.parent)
        self.engine = create_engine(sqlite_url(self.path), future=True)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False, future=True)
        self.session = self.session_factory()

    def close(self) -> None:
        self.session.close()
        self.engine.dispose()

    def init(self) -> None:
        run_migrations(self.path)
        ensure_private_file(self.path)

    def ingest_input(self, record: Any) -> IngestResult:
        """Store one real source occurrence while deduplicating only its content."""

        source_key = record.source_key() if hasattr(record, "source_key") else _source_key(record)
        now = utc_now()
        affected_pattern_ids: set[int] = set()
        with self.session_factory.begin() as session:
            existing_occurrence = session.scalar(
                select(SourceOccurrenceModel).where(
                    SourceOccurrenceModel.source_type == record.source_type,
                    SourceOccurrenceModel.source_key == source_key,
                )
            )
            if (
                existing_occurrence is None
                and (record.session_id or record.source_id)
            ):
                # Adopt a pre-v2 occurrence key lazily. Stable provider IDs
                # identify the message; the log file may be moved or copied.
                legacy_occurrences = list(
                    session.scalars(
                        select(SourceOccurrenceModel).where(
                            SourceOccurrenceModel.source_type == record.source_type,
                            SourceOccurrenceModel.session_id == record.session_id,
                            SourceOccurrenceModel.source_id == record.source_id,
                        )
                    )
                )
                if len(legacy_occurrences) == 1:
                    existing_occurrence = legacy_occurrences[0]
                    existing_occurrence.source_key = source_key
            if existing_occurrence is not None:
                existing_content = session.get(InputModel, existing_occurrence.input_id)
                if existing_content is None or existing_content.text != record.text:
                    raise ValueError(
                        f"Source occurrence changed content: {record.source_type}:{record.source_id}"
                    )
                result = IngestResult(
                    content_id=int(existing_occurrence.input_id),
                    occurrence_id=int(existing_occurrence.id),
                    content_created=False,
                    occurrence_created=False,
                )
            else:
                content = session.scalar(
                    select(InputModel).where(InputModel.content_hash == record.content_hash)
                )
                if content is not None and content.text != record.text:
                    # A pre-v2 uppercase row may occupy the hash that now
                    # correctly belongs to its lowercase variant. Move the
                    # legacy row to its case-sensitive identity before insert.
                    if content.content_hash != legacy_content_hash(content.text):
                        raise ValueError("Content hash collision for different normalized text")
                    upgraded_hash = content_hash(content.text)
                    collision = session.scalar(
                        select(InputModel.id).where(
                            InputModel.content_hash == upgraded_hash,
                            InputModel.id != content.id,
                        )
                    )
                    if collision is not None:
                        raise ValueError("Cannot adopt legacy content hash because the target already exists")
                    content.content_hash = upgraded_hash
                    session.flush()
                    content = None
                if content is None:
                    legacy = session.scalar(
                        select(InputModel).where(
                            InputModel.content_hash == legacy_content_hash(record.text)
                        )
                    )
                    # Older versions hashed case-insensitively. Adopt an exact
                    # textual match lazily, but never reuse it for case-only
                    # variants because capitalization changes the analysis.
                    if legacy is not None and legacy.text == record.text:
                        legacy.content_hash = record.content_hash
                        content = legacy
                content_created = content is None
                if content is None:
                    content = InputModel(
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
                        extra={**dict(record.metadata), "source_count": 1},
                    )
                    session.add(content)
                    session.flush()

                occurrence = SourceOccurrenceModel(
                    input_id=int(content.id),
                    source_type=record.source_type,
                    source_id=record.source_id,
                    source_path=record.source_path,
                    session_id=record.session_id,
                    source_key=source_key,
                    occurred_at=record.created_at,
                    ingested_at=now,
                    analyzed_at=now if content.analyzed else None,
                    context_tags=list(record.context_tags),
                    extra=dict(record.metadata),
                    public_source_summary=public_source_summary(
                        record.source_type,
                        record.session_id,
                        record.source_id,
                        record.source_path,
                    ),
                )
                session.add(occurrence)
                session.flush()

                if not content_created:
                    metadata = dict(content.extra or {})
                    metadata["source_count"] = int(
                        session.scalar(
                            select(func.count())
                            .select_from(SourceOccurrenceModel)
                            .where(SourceOccurrenceModel.input_id == content.id)
                        )
                        or 0
                    )
                    content.extra = metadata

                if content.analyzed:
                    affected_pattern_ids.update(
                        _materialize_observations_for_occurrence(session, occurrence)
                    )
                for pattern_id in affected_pattern_ids:
                    _refresh_pattern_aggregate(session, pattern_id)
                    _pull_review_due_forward(session, pattern_id, now)

                result = IngestResult(
                    content_id=int(content.id),
                    occurrence_id=int(occurrence.id),
                    content_created=content_created,
                    occurrence_created=True,
                )
        self.session.expire_all()
        return result

    def add_input(self, record: Any) -> int | None:
        """Compatibility wrapper returning None only for the same source occurrence."""

        result = self.ingest_input(record)
        return result.content_id if result.occurrence_created else None

    def merge_duplicate_source(self, record: Any) -> None:
        self.ingest_input(record)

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
        now = utc_now()
        with self.session_factory.begin() as session:
            row = session.get(InputModel, input_id)
            if row:
                row.analyzed = True
                for occurrence in session.scalars(
                    select(SourceOccurrenceModel).where(SourceOccurrenceModel.input_id == input_id)
                ):
                    occurrence.analyzed_at = occurrence.analyzed_at or now
        self.session.expire_all()

    def claim_analysis(self, input_id: int, spec: AnalysisSpec) -> AnalysisClaim:
        now = utc_now()
        run_key = spec.run_key(input_id)
        with self.session_factory.begin() as session:
            run = session.scalar(
                select(AnalysisRunModel).where(
                    AnalysisRunModel.input_id == input_id,
                    AnalysisRunModel.run_key == run_key,
                )
            )
            if run is not None and run.status == "succeeded":
                return AnalysisClaim(int(run.id), False, "succeeded")
            if run is None:
                run = AnalysisRunModel(
                    input_id=input_id,
                    run_key=run_key,
                    analyzer=spec.analyzer,
                    analyzer_version=spec.analyzer_version,
                    model=spec.model,
                    prompt_version=spec.prompt_version,
                    schema_version=spec.schema_version,
                    config_fingerprint=spec.config_fingerprint,
                    status="running",
                    attempt_count=1,
                    started_at=now,
                    created_at=now,
                    updated_at=now,
                )
                session.add(run)
                session.flush()
            else:
                run.status = "running"
                run.attempt_count += 1
                run.error = None
                run.started_at = now
                run.finished_at = None
                run.updated_at = now
            claim = AnalysisClaim(int(run.id), True, "running")
        self.session.expire_all()
        return claim

    def fail_analysis(self, run_id: int, error_message: str) -> None:
        with self.session_factory.begin() as session:
            run = session.get(AnalysisRunModel, run_id)
            if run is not None and run.status != "succeeded":
                run.status = "failed"
                run.error = error_message[:2000]
                run.finished_at = utc_now()
                run.updated_at = run.finished_at
        self.session.expire_all()

    def complete_analysis(
        self,
        run_id: int,
        input_id: int,
        issues: Iterable[CandidateIssue],
        events: Iterable[LearningEvent],
    ) -> AnalysisCommitResult:
        issue_list = list(issues)
        event_list = list(events)
        now = utc_now()
        affected_patterns: set[int] = set()
        observation_count = 0
        with self.session_factory.begin() as session:
            run = session.get(AnalysisRunModel, run_id)
            if run is None or int(run.input_id) != input_id:
                raise ValueError(f"Analysis run not found for input {input_id}: {run_id}")
            if run.status == "succeeded":
                return AnalysisCommitResult(
                    candidate_count=int(
                        session.scalar(
                            select(func.count())
                            .select_from(CandidateIssueModel)
                            .where(CandidateIssueModel.analysis_run_id == run_id)
                        )
                        or 0
                    ),
                    event_count=int(
                        session.scalar(
                            select(func.count())
                            .select_from(LearningEventModel)
                            .where(LearningEventModel.analysis_run_id == run_id)
                        )
                        or 0
                    ),
                    observation_count=int(
                        session.scalar(
                            select(func.count())
                            .select_from(LearningObservationModel)
                            .join(
                                LearningEventModel,
                                LearningEventModel.id == LearningObservationModel.learning_event_id,
                            )
                            .where(LearningEventModel.analysis_run_id == run_id)
                        )
                        or 0
                    ),
                )

            old_events = session.execute(
                select(LearningEventModel.id, LearningEventModel.pattern_id).where(
                    LearningEventModel.analysis_run_id == run_id
                )
            ).all()
            old_event_ids = [int(event_id) for event_id, _pattern_id in old_events]
            affected_patterns.update(
                int(pattern_id)
                for _event_id, pattern_id in old_events
                if pattern_id is not None
            )
            session.execute(
                delete(CandidateIssueModel).where(CandidateIssueModel.analysis_run_id == run_id)
            )
            if old_event_ids:
                session.execute(
                    delete(LearningObservationModel).where(
                        LearningObservationModel.learning_event_id.in_(old_event_ids)
                    )
                )
            session.execute(
                delete(LearningEventModel).where(LearningEventModel.analysis_run_id == run_id)
            )
            for issue in issue_list:
                session.add(_candidate_model(issue, run_id=run_id))

            occurrences = list(
                session.scalars(
                    select(SourceOccurrenceModel).where(SourceOccurrenceModel.input_id == input_id)
                )
            )
            for event_value in event_list:
                if event_value.input_id != input_id:
                    raise ValueError("Learning event belongs to a different input")
                pattern = _upsert_pattern(session, event_value)
                model = _learning_event_model(event_value, int(pattern.id), run_id, now)
                session.add(model)
                session.flush()
                if pattern.example_event_id is None:
                    pattern.example_event_id = int(model.id)
                _ensure_review_state(session, "pattern", int(pattern.id))
                affected_patterns.add(int(pattern.id))
                for occurrence in occurrences:
                    session.add(
                        LearningObservationModel(
                            occurrence_id=int(occurrence.id),
                            learning_event_id=int(model.id),
                            pattern_id=int(pattern.id),
                            occurred_at=occurrence.occurred_at,
                        )
                    )
                    observation_count += 1

            content = session.get(InputModel, input_id)
            if content is None:
                raise ValueError(f"Input not found: {input_id}")
            content.analyzed = True
            for occurrence in occurrences:
                occurrence.analyzed_at = occurrence.analyzed_at or now
            session.flush()
            for pattern_id in affected_patterns:
                _refresh_pattern_aggregate(session, pattern_id)
                _pull_review_due_forward(session, pattern_id, now)

            run.status = "succeeded"
            run.error = None
            run.result_json = {
                "candidates": [asdict(issue) for issue in issue_list],
                "events": [asdict(event_value) for event_value in event_list],
            }
            run.finished_at = now
            run.updated_at = now
        self.session.expire_all()
        return AnalysisCommitResult(len(issue_list), len(event_list), observation_count)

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

    def learning_events_for_input(self, input_id: int) -> list[LearningEventModel]:
        return list(
            self.session.scalars(
                select(LearningEventModel)
                .where(
                    LearningEventModel.input_id == input_id,
                    LearningEventModel.ignored.is_(False),
                )
                .order_by(LearningEventModel.review_priority.desc(), LearningEventModel.id.asc())
            )
        )

    def add_learning_event(self, event: LearningEvent) -> int:
        now = utc_now()
        with self.session_factory.begin() as session:
            pattern = _upsert_pattern(session, event)
            row = _learning_event_model(event, int(pattern.id), None, now)
            session.add(row)
            session.flush()
            if pattern.example_event_id is None:
                pattern.example_event_id = int(row.id)
            _ensure_review_state(session, "pattern", int(pattern.id))
            occurrences = list(
                session.scalars(
                    select(SourceOccurrenceModel).where(SourceOccurrenceModel.input_id == event.input_id)
                )
            )
            for occurrence in occurrences:
                session.add(
                    LearningObservationModel(
                        occurrence_id=int(occurrence.id),
                        learning_event_id=int(row.id),
                        pattern_id=int(pattern.id),
                        occurred_at=occurrence.occurred_at,
                    )
                )
            session.flush()
            _refresh_pattern_aggregate(session, int(pattern.id))
            if occurrences and not event.ignored:
                _pull_review_due_forward(session, int(pattern.id), now)
            event_id = int(row.id)
        self.session.expire_all()
        return event_id

    def upsert_pattern(self, event: LearningEvent) -> int:
        with self.session_factory.begin() as session:
            row = _upsert_pattern(session, event)
            session.flush()
            pattern_id = int(row.id)
        self.session.expire_all()
        return pattern_id

    def ensure_review_state(self, object_type: str, object_id: int, priority: float = 1.0) -> None:
        del priority
        with self.session_factory.begin() as session:
            _ensure_review_state(session, object_type, object_id)
        self.session.expire_all()

    def due_patterns(self, limit: int = 20) -> list[RowView]:
        now = utc_now()
        statement = (
            select(ErrorPatternModel, ReviewStateModel)
            .join(
                ReviewStateModel,
                (ReviewStateModel.object_type == "pattern") & (ReviewStateModel.object_id == ErrorPatternModel.id),
            )
            .where(
                ErrorPatternModel.trigger_count > 0,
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

    def top_patterns_for_review(
        self,
        due_before: str,
        limit: int = 3,
    ) -> list[RowView]:
        """Return active FSRS cards due by the requested cutoff."""

        statement = (
            select(ErrorPatternModel, ReviewStateModel)
            .join(
                ReviewStateModel,
                (ReviewStateModel.object_type == "pattern")
                & (ReviewStateModel.object_id == ErrorPatternModel.id),
            )
            .where(
                ErrorPatternModel.trigger_count > 0,
                ReviewStateModel.due_at <= due_before,
                (ErrorPatternModel.cooldown_until.is_(None))
                | (ErrorPatternModel.cooldown_until <= due_before),
            )
            .order_by(
                ErrorPatternModel.priority.desc(),
                ReviewStateModel.lapse_count.desc(),
                ReviewStateModel.due_at.asc(),
                ErrorPatternModel.trigger_count.desc(),
                ErrorPatternModel.last_triggered_at.desc(),
            )
            .limit(limit)
        )
        patterns: list[RowView] = []
        for pattern, state in self.session.execute(statement).all():
            observation_ids = tuple(
                int(value)
                for value in self.session.scalars(
                    select(LearningObservationModel.id)
                    .join(
                        LearningEventModel,
                        LearningEventModel.id == LearningObservationModel.learning_event_id,
                    )
                    .where(
                        LearningObservationModel.pattern_id == pattern.id,
                        LearningObservationModel.reviewed_at.is_(None),
                        LearningEventModel.ignored.is_(False),
                    )
                    .order_by(LearningObservationModel.occurred_at.desc())
                )
            )
            view = pattern_review_view(pattern, state)
            view.update(
                event_count=len(observation_ids),
                observation_ids=",".join(str(value) for value in observation_ids),
                event_ids=observation_ids,
            )
            patterns.append(view)
        return patterns

    def review_examples_for_pattern(self, pattern_id: int, limit: int = 2) -> list[RowView]:
        """Prefer recent unreviewed observations, then recent reviewed history."""

        review_rank = case(
            (LearningObservationModel.reviewed_at.is_(None), 0),
            else_=1,
        )
        event_ids = tuple(
            int(value)
            for value in self.session.scalars(
                select(LearningEventModel.id)
                .join(
                    LearningObservationModel,
                    LearningObservationModel.learning_event_id == LearningEventModel.id,
                )
                .where(
                    LearningObservationModel.pattern_id == pattern_id,
                    LearningEventModel.ignored.is_(False),
                )
                .group_by(LearningEventModel.id)
                .order_by(
                    func.min(review_rank).asc(),
                    func.max(LearningObservationModel.occurred_at).desc(),
                )
                .limit(limit)
            )
        )
        examples: list[RowView] = []
        for event_id in event_ids:
            row = self.session.execute(
                select(LearningEventModel, SourceOccurrenceModel, LearningObservationModel)
                .join(
                    LearningObservationModel,
                    LearningObservationModel.learning_event_id == LearningEventModel.id,
                )
                .join(
                    SourceOccurrenceModel,
                    SourceOccurrenceModel.id == LearningObservationModel.occurrence_id,
                )
                .where(LearningEventModel.id == event_id)
                .order_by(
                    review_rank.asc(),
                    LearningObservationModel.occurred_at.desc(),
                )
                .limit(1)
            ).first()
            if row is None:
                continue
            event, occurrence, observation = row
            examples.append(event_occurrence_view(event, occurrence, observation))
        return examples

    def events_for_pattern(self, pattern_id: int, limit: int = 3) -> list[RowView]:
        statement = (
            select(LearningEventModel, SourceOccurrenceModel, LearningObservationModel)
            .join(
                LearningObservationModel,
                LearningObservationModel.learning_event_id == LearningEventModel.id,
            )
            .join(
                SourceOccurrenceModel,
                SourceOccurrenceModel.id == LearningObservationModel.occurrence_id,
            )
            .where(
                LearningObservationModel.pattern_id == pattern_id,
                LearningEventModel.ignored.is_(False),
            )
            .order_by(LearningObservationModel.occurred_at.desc())
            .limit(limit)
        )
        return [
            event_occurrence_view(event, occurrence, observation)
            for event, occurrence, observation in self.session.execute(statement).all()
        ]

    def events_for_pattern_between(self, pattern_id: int, start_date: str, end_date: str, limit: int = 3) -> list[RowView]:
        statement = (
            select(LearningEventModel, SourceOccurrenceModel, LearningObservationModel)
            .join(
                LearningObservationModel,
                LearningObservationModel.learning_event_id == LearningEventModel.id,
            )
            .join(
                SourceOccurrenceModel,
                SourceOccurrenceModel.id == LearningObservationModel.occurrence_id,
            )
            .where(
                LearningObservationModel.pattern_id == pattern_id,
                LearningEventModel.ignored.is_(False),
                LearningObservationModel.occurred_at >= start_date,
                LearningObservationModel.occurred_at < end_date,
            )
            .order_by(LearningObservationModel.occurred_at.desc())
            .limit(limit)
        )
        return [
            event_occurrence_view(event, occurrence, observation)
            for event, occurrence, observation in self.session.execute(statement).all()
        ]

    def mark_pattern_events_reviewed(
        self,
        pattern_id: int,
        event_ids: list[int] | None = None,
        *,
        observation_ids: list[int] | None = None,
    ) -> None:
        """Mark only the concrete occurrence observations included in a review."""

        selected_ids = observation_ids if observation_ids is not None else event_ids
        now = utc_now()
        with self.session_factory.begin() as session:
            statement = select(LearningObservationModel).where(
                LearningObservationModel.pattern_id == pattern_id
            )
            if selected_ids is not None:
                if selected_ids:
                    statement = statement.where(LearningObservationModel.id.in_(selected_ids))
                else:
                    statement = statement.where(LearningObservationModel.id.is_(None))
            _mark_observations_reviewed_in_session(
                session,
                list(session.scalars(statement)),
                now,
            )
        self.session.expire_all()

    def complete_daily_review(
        self,
        items: Iterable[tuple[int, Iterable[int]]],
        result: str,
    ) -> DailyReviewCommitResult:
        """Complete one rendered daily-review draft and schedule every pattern."""

        normalized_items = tuple(
            (int(pattern_id), tuple(dict.fromkeys(int(value) for value in observation_ids)))
            for pattern_id, observation_ids in items
        )
        try:
            with self.session_factory.begin() as session:
                return _complete_daily_review_in_session(
                    session,
                    normalized_items,
                    result,
                    utc_now(),
                )
        finally:
            self.session.expire_all()

    def all_patterns(self, limit: int = 100) -> list[ErrorPatternModel]:
        return list(
            self.session.scalars(
                select(ErrorPatternModel)
                .where(ErrorPatternModel.trigger_count > 0)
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
                func.count(LearningObservationModel.id).label("event_count"),
                func.min(LearningObservationModel.occurred_at).label("first_event_at"),
                func.max(LearningObservationModel.occurred_at).label("last_event_at"),
            )
            .join(LearningObservationModel, LearningObservationModel.pattern_id == ErrorPatternModel.id)
            .join(
                LearningEventModel,
                LearningEventModel.id == LearningObservationModel.learning_event_id,
            )
            .where(
                LearningEventModel.ignored.is_(False),
                LearningObservationModel.occurred_at >= start_date,
                LearningObservationModel.occurred_at < end_date,
            )
            .group_by(ErrorPatternModel.id)
            .order_by(
                func.count(LearningObservationModel.id).desc(),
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

    def activity_totals_between(self, start_date: str, end_date: str) -> dict[str, int]:
        event_count = int(
            self.session.scalar(
                select(func.count())
                .select_from(LearningObservationModel)
                .join(
                    LearningEventModel,
                    LearningEventModel.id == LearningObservationModel.learning_event_id,
                )
                .where(
                    LearningEventModel.ignored.is_(False),
                    LearningObservationModel.occurred_at >= start_date,
                    LearningObservationModel.occurred_at < end_date,
                )
            )
            or 0
        )
        pattern_count = int(
            self.session.scalar(
                select(func.count(func.distinct(LearningObservationModel.pattern_id))).where(
                    LearningObservationModel.occurred_at >= start_date,
                    LearningObservationModel.occurred_at < end_date,
                )
            )
            or 0
        )
        rows = self.session.execute(
            select(InputModel.text)
            .join(SourceOccurrenceModel, SourceOccurrenceModel.input_id == InputModel.id)
            .where(
                SourceOccurrenceModel.analyzed_at.is_not(None),
                SourceOccurrenceModel.occurred_at >= start_date,
                SourceOccurrenceModel.occurred_at < end_date,
            )
        ).all()
        word_count = sum(
            len(re.findall(r"\b[A-Za-z][A-Za-z'’-]*\b", str(text)))
            for (text,) in rows
        )
        return {
            "event_count": event_count,
            "pattern_count": pattern_count,
            "occurrence_count": len(rows),
            "word_count": word_count,
        }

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
        with self.session_factory.begin() as session:
            row = session.get(ErrorPatternModel, pattern_id)
            if row:
                row.cooldown_until = cooldown_until
                row.updated_at = utc_now()
        self.session.expire_all()

    def record_review(
        self,
        object_type: str,
        object_id: int,
        result: str,
        update: ScheduleUpdate | str,
        stability: float | None = None,
        difficulty: float | None = None,
    ) -> None:
        if isinstance(update, ScheduleUpdate):
            schedule_update = update
        else:
            schedule_update = ScheduleUpdate(
                due_at=update,
                stability=float(stability or 0.0),
                difficulty=float(difficulty or 0.0),
                fsrs_state=1,
                fsrs_step=None,
                reviewed_at=utc_now(),
            )
        with self.session_factory.begin() as session:
            _record_review_in_session(
                session,
                object_type,
                object_id,
                result,
                schedule_update,
            )
        self.session.expire_all()

    def add_practice_session(self, pattern_id: int, prompt: str, rounds: int, result: str | None = None) -> int:
        with self.session_factory.begin() as session:
            row = PracticeSessionModel(
                pattern_id=pattern_id,
                prompt=prompt,
                rounds=rounds,
                result=None,
                completed_at=None,
            )
            session.add(row)
            session.flush()
            if result is not None:
                _complete_practice_session_in_session(session, row, result)
            session_id = int(row.id)
        self.session.expire_all()
        return session_id

    def complete_practice_session(self, session_id: int, result: str) -> int | None:
        """Complete one practice and advance its review card in one transaction."""

        try:
            with self.session_factory.begin() as session:
                row = session.get(PracticeSessionModel, session_id)
                if row is None:
                    return None
                return _complete_practice_session_in_session(session, row, result)
        finally:
            self.session.expire_all()

    def record_practice_session_result(self, session_id: int, result: str) -> int | None:
        """Backward-compatible alias for atomic practice completion."""

        return self.complete_practice_session(session_id, result)

    def record_latest_practice_result(self, pattern_id: int, result: str) -> bool:
        row = self.session.scalar(
            select(PracticeSessionModel)
            .where(PracticeSessionModel.pattern_id == pattern_id)
            .order_by(PracticeSessionModel.id.desc())
            .limit(1)
        )
        if not row:
            return False
        return self.record_practice_session_result(int(row.id), result) is not None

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
            "source_occurrences": count_rows(self.session, SourceOccurrenceModel),
            "pending_inputs": int(
                self.session.scalar(select(func.count()).select_from(InputModel).where(InputModel.analyzed.is_(False))) or 0
            ),
            "candidate_issues": count_rows(self.session, CandidateIssueModel),
            "learning_events": count_rows(self.session, LearningEventModel),
            "learning_observations": count_rows(self.session, LearningObservationModel),
            "analysis_runs": count_rows(self.session, AnalysisRunModel),
            "error_patterns": count_rows(self.session, ErrorPatternModel),
        }


def _source_key(record: Any) -> str:
    session_id = str(record.session_id)
    source_id = str(record.source_id)
    identity_parts = [str(record.source_type), session_id, source_id]
    if not session_id and not source_id:
        identity_parts.append(str(record.source_path))
    identity = "\x1f".join(identity_parts)
    return hashlib.sha256(f"engrain-source-key-v2\x1f{identity}".encode("utf-8")).hexdigest()


def _candidate_model(issue: CandidateIssue, run_id: int | None) -> CandidateIssueModel:
    return CandidateIssueModel(
        input_id=issue.input_id,
        analysis_run_id=run_id,
        rule_id=issue.rule_id,
        category=issue.category,
        message=issue.message,
        offset=issue.offset,
        length=issue.length,
        replacements=list(issue.replacements),
        confidence=issue.confidence,
        raw_payload=dict(issue.raw_payload),
    )


def _learning_event_model(
    value: LearningEvent,
    pattern_id: int,
    run_id: int | None,
    analyzed_at: str,
) -> LearningEventModel:
    key = value.pattern_key or provisional_pattern_key(value.issue_type, value.reusable_rule)
    return LearningEventModel(
        input_id=value.input_id,
        analysis_run_id=run_id,
        pattern_id=pattern_id,
        pattern_key=key,
        original_text=value.original_text,
        natural_text=value.natural_text,
        issue_type=value.issue_type,
        explanation=value.explanation,
        reusable_rule=value.reusable_rule,
        similar_expressions=list(value.similar_expressions),
        practice_type=value.practice_type,
        severity=value.severity,
        review_priority=value.review_priority,
        output_markdown=value.output_markdown,
        output_anki=value.output_anki,
        source_summary=value.source_summary,
        generated_by=value.generated_by,
        ignored=value.ignored,
        analyzed_at=analyzed_at,
    )


def _upsert_pattern(session: Session, value: LearningEvent) -> ErrorPatternModel:
    key = value.pattern_key or provisional_pattern_key(value.issue_type, value.reusable_rule)
    signature = pattern_signature(value.issue_type, value.reusable_rule)
    now = utc_now()
    row = session.scalar(
        select(ErrorPatternModel).where(ErrorPatternModel.pattern_key == key)
    )
    if row is None:
        legacy = session.scalar(
            select(ErrorPatternModel).where(ErrorPatternModel.signature == signature)
        )
        if legacy is not None and str(legacy.pattern_key).startswith("legacy:"):
            legacy.pattern_key = key
            row = legacy
    if row is not None:
        row.priority = max(float(row.priority), value.review_priority)
        row.severity = max(int(row.severity), value.severity)
        row.issue_type = value.issue_type
        row.reusable_rule = value.reusable_rule
        row.title = value.reusable_rule[:96]
        row.updated_at = now
        return row

    stored_signature = signature
    if session.scalar(
        select(ErrorPatternModel.id).where(ErrorPatternModel.signature == stored_signature)
    ) is not None:
        stored_signature = f"{signature}::{hashlib.sha256(key.encode('utf-8')).hexdigest()[:12]}"
    row = ErrorPatternModel(
        pattern_key=key,
        signature=stored_signature,
        title=value.reusable_rule[:96],
        issue_type=value.issue_type,
        reusable_rule=value.reusable_rule,
        severity=value.severity,
        priority=value.review_priority,
        trigger_count=0,
        last_triggered_at=now,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    return row


def _ensure_review_state(session: Session, object_type: str, object_id: int) -> ReviewStateModel:
    existing = session.scalar(
        select(ReviewStateModel).where(
            ReviewStateModel.object_type == object_type,
            ReviewStateModel.object_id == object_id,
        )
    )
    if existing is not None:
        return existing
    card = new_card_state(object_id)
    row = ReviewStateModel(
        object_type=object_type,
        object_id=object_id,
        stability=card["stability"],
        difficulty=card["difficulty"],
        due_at=card["due_at"],
        lapse_count=0,
        scheduler_name=card["scheduler_name"],
        fsrs_state=card["fsrs_state"],
        fsrs_step=card["fsrs_step"],
    )
    session.add(row)
    session.flush()
    return row


def _record_review_in_session(
    session: Session,
    object_type: str,
    object_id: int,
    result: str,
    schedule_update: ScheduleUpdate,
) -> None:
    row = session.scalar(
        select(ReviewStateModel).where(
            ReviewStateModel.object_type == object_type,
            ReviewStateModel.object_id == object_id,
        )
    )
    if row is None:
        raise ValueError(f"Review state not found: {object_type}:{object_id}")
    row.due_at = schedule_update.due_at
    row.stability = schedule_update.stability
    row.difficulty = schedule_update.difficulty
    row.scheduler_name = "fsrs-6"
    row.fsrs_state = schedule_update.fsrs_state
    row.fsrs_step = schedule_update.fsrs_step
    row.last_reviewed_at = schedule_update.reviewed_at
    row.last_result = result
    row.lapse_count += 1 if result == "again" else 0
    session.add(
        ReviewHistoryModel(
            object_type=object_type,
            object_id=object_id,
            result=result,
            reviewed_at=schedule_update.reviewed_at,
            next_due=schedule_update.due_at,
        )
    )


def _mark_observations_reviewed_in_session(
    session: Session,
    observations: Iterable[LearningObservationModel],
    reviewed_at: str,
) -> tuple[int, ...]:
    completed_ids: list[int] = []
    affected_event_ids: set[int] = set()
    for observation in observations:
        observation.reviewed_at = observation.reviewed_at or reviewed_at
        completed_ids.append(int(observation.id))
        affected_event_ids.add(int(observation.learning_event_id))

    session.flush()
    for learning_event_id in affected_event_ids:
        remaining = int(
            session.scalar(
                select(func.count())
                .select_from(LearningObservationModel)
                .where(
                    LearningObservationModel.learning_event_id == learning_event_id,
                    LearningObservationModel.reviewed_at.is_(None),
                )
            )
            or 0
        )
        if remaining == 0:
            event_row = session.get(LearningEventModel, learning_event_id)
            if event_row is not None:
                event_row.reviewed_in_daily = True
    return tuple(completed_ids)


def _complete_daily_review_in_session(
    session: Session,
    items: tuple[tuple[int, tuple[int, ...]], ...],
    result: str,
    reviewed_at: str,
) -> DailyReviewCommitResult:
    completed_ids: list[int] = []
    schedules: list[DailyReviewScheduleResult] = []
    reviewed_datetime = datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
    for pattern_id, observation_ids in items:
        pattern = session.get(ErrorPatternModel, pattern_id)
        state = session.scalar(
            select(ReviewStateModel).where(
                ReviewStateModel.object_type == "pattern",
                ReviewStateModel.object_id == pattern_id,
            )
        )
        if pattern is None or state is None:
            raise ValueError(f"Daily review state not found: pattern:{pattern_id}")

        observations: list[LearningObservationModel] = []
        if observation_ids:
            observations = list(
                session.scalars(
                    select(LearningObservationModel).where(
                        LearningObservationModel.pattern_id == pattern_id,
                        LearningObservationModel.id.in_(observation_ids),
                    )
                )
            )
            found_ids = {int(observation.id) for observation in observations}
            missing_ids = set(observation_ids) - found_ids
            if missing_ids:
                missing = ", ".join(str(value) for value in sorted(missing_ids))
                raise ValueError(
                    f"Daily review draft is stale; observations are missing: {missing}"
                )

        completed_ids.extend(
            _mark_observations_reviewed_in_session(session, observations, reviewed_at)
        )
        schedule_update = schedule_review(
            pattern_review_view(pattern, state),
            result,
            now=reviewed_datetime,
        )
        _record_review_in_session(
            session,
            "pattern",
            pattern_id,
            result,
            schedule_update,
        )
        pattern.cooldown_until = None
        pattern.updated_at = reviewed_at
        schedules.append(
            DailyReviewScheduleResult(
                pattern_id=pattern_id,
                result=result,
                next_due=schedule_update.due_at,
            )
        )
    return DailyReviewCommitResult(tuple(completed_ids), tuple(schedules))


def _complete_practice_session_in_session(
    session: Session,
    practice: PracticeSessionModel,
    result: str,
) -> int:
    pattern_id = int(practice.pattern_id)
    if practice.completed_at is not None:
        if practice.result == result:
            return pattern_id
        raise ValueError(
            f"Practice session {practice.id} is already completed with result {practice.result}"
        )

    pattern = session.get(ErrorPatternModel, pattern_id)
    state = session.scalar(
        select(ReviewStateModel).where(
            ReviewStateModel.object_type == "pattern",
            ReviewStateModel.object_id == pattern_id,
        )
    )
    if pattern is None or state is None:
        raise ValueError(f"Review state not found: pattern:{pattern_id}")

    schedule_update = schedule_review(pattern_review_view(pattern, state), result)
    practice.result = result
    practice.completed_at = schedule_update.reviewed_at
    _record_review_in_session(
        session,
        "pattern",
        pattern_id,
        result,
        schedule_update,
    )
    return pattern_id


def _materialize_observations_for_occurrence(
    session: Session,
    occurrence: SourceOccurrenceModel,
) -> set[int]:
    affected: set[int] = set()
    events = list(
        session.scalars(
            select(LearningEventModel).where(
                LearningEventModel.input_id == occurrence.input_id,
                LearningEventModel.ignored.is_(False),
            )
        )
    )
    for learning_event in events:
        existing = session.scalar(
            select(LearningObservationModel.id).where(
                LearningObservationModel.occurrence_id == occurrence.id,
                LearningObservationModel.learning_event_id == learning_event.id,
            )
        )
        if existing is not None:
            continue
        session.add(
            LearningObservationModel(
                occurrence_id=int(occurrence.id),
                learning_event_id=int(learning_event.id),
                pattern_id=learning_event.pattern_id,
                occurred_at=occurrence.occurred_at,
            )
        )
        if learning_event.pattern_id is not None:
            affected.add(int(learning_event.pattern_id))
    session.flush()
    return affected


def _refresh_pattern_aggregate(session: Session, pattern_id: int) -> None:
    count, latest = session.execute(
        select(
            func.count(LearningObservationModel.id),
            func.max(LearningObservationModel.occurred_at),
        )
        .join(
            LearningEventModel,
            LearningEventModel.id == LearningObservationModel.learning_event_id,
        )
        .where(
            LearningObservationModel.pattern_id == pattern_id,
            LearningEventModel.ignored.is_(False),
        )
    ).one()
    row = session.get(ErrorPatternModel, pattern_id)
    if row is None:
        return
    row.trigger_count = int(count or 0)
    if latest:
        row.last_triggered_at = str(latest)
    row.example_event_id = session.scalar(
        select(LearningEventModel.id)
        .where(
            LearningEventModel.pattern_id == pattern_id,
            LearningEventModel.ignored.is_(False),
        )
        .order_by(
            LearningEventModel.review_priority.desc(),
            LearningEventModel.id.asc(),
        )
        .limit(1)
    )
    row.updated_at = utc_now()


def _pull_review_due_forward(session: Session, pattern_id: int, due_at: str) -> None:
    """Make new mistake evidence due without rewriting the card's FSRS memory state."""

    state = session.scalar(
        select(ReviewStateModel).where(
            ReviewStateModel.object_type == "pattern",
            ReviewStateModel.object_id == pattern_id,
        )
    )
    if state is not None and state.due_at > due_at:
        state.due_at = due_at
    pattern = session.get(ErrorPatternModel, pattern_id)
    if pattern is not None:
        pattern.cooldown_until = None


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
            "scheduler_name": state.scheduler_name,
            "fsrs_state": state.fsrs_state,
            "fsrs_step": state.fsrs_step,
            "last_reviewed_at": state.last_reviewed_at,
            "last_result": state.last_result,
        }
    )
    return view


def event_occurrence_view(
    event: LearningEventModel,
    occurrence: SourceOccurrenceModel,
    observation: LearningObservationModel,
) -> RowView:
    view = model_view(event)
    view.update(
        {
            "observation_id": observation.id,
            "occurred_at": observation.occurred_at,
            "reviewed_at": observation.reviewed_at,
            "source_type": occurrence.source_type,
            "source_id": occurrence.source_id,
            "source_path": occurrence.source_path,
            "session_id": occurrence.session_id,
            "source_summary": occurrence.public_source_summary,
        }
    )
    return view


__all__ = [
    "AnalysisClaim",
    "AnalysisCommitResult",
    "DailyReviewCommitResult",
    "DailyReviewScheduleResult",
    "IngestResult",
    "SQLAlchemyError",
    "Store",
    "pattern_signature",
]
