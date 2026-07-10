from __future__ import annotations

import json
from typing import Any

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, text as sql_text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class RowAccessMixin:
    def __getitem__(self, key: str) -> Any:
        if key == "metadata":
            return json.dumps(getattr(self, "extra"), ensure_ascii=True)
        for attribute in self.__mapper__.column_attrs:
            if attribute.columns[0].name == key:
                return getattr(self, attribute.key)
        raise KeyError(key)

    def keys(self) -> list[str]:
        return [column.name for column in self.__table__.columns]


class RowView(dict[str, Any]):
    def __getattr__(self, key: str) -> Any:
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc


class InputModel(RowAccessMixin, Base):
    __tablename__ = "inputs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_type: Mapped[str] = mapped_column(String, nullable=False)
    source_id: Mapped[str] = mapped_column(String, nullable=False)
    source_path: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    session_id: Mapped[str] = mapped_column(String, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    context_tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    desensitized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    analyzed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    content_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    extra: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)
    inserted_at: Mapped[str] = mapped_column(String, nullable=False, server_default=sql_text("CURRENT_TIMESTAMP"))

    candidate_issues: Mapped[list["CandidateIssueModel"]] = relationship(
        back_populates="input",
        cascade="all, delete-orphan",
    )
    learning_events: Mapped[list["LearningEventModel"]] = relationship(
        back_populates="input",
        cascade="all, delete-orphan",
    )
    source_occurrences: Mapped[list["SourceOccurrenceModel"]] = relationship(
        back_populates="input",
        cascade="all, delete-orphan",
    )
    analysis_runs: Mapped[list["AnalysisRunModel"]] = relationship(
        back_populates="input",
        cascade="all, delete-orphan",
    )


class SourceOccurrenceModel(RowAccessMixin, Base):
    __tablename__ = "source_occurrences"
    __table_args__ = (
        UniqueConstraint("source_type", "source_key", name="uq_source_occurrences_source"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    input_id: Mapped[int] = mapped_column(ForeignKey("inputs.id", ondelete="CASCADE"), nullable=False)
    source_type: Mapped[str] = mapped_column(String, nullable=False)
    source_id: Mapped[str] = mapped_column(String, nullable=False)
    source_path: Mapped[str] = mapped_column(String, nullable=False)
    session_id: Mapped[str] = mapped_column(String, nullable=False)
    source_key: Mapped[str] = mapped_column(String, nullable=False)
    occurred_at: Mapped[str] = mapped_column(String, nullable=False)
    ingested_at: Mapped[str] = mapped_column(String, nullable=False, server_default=sql_text("CURRENT_TIMESTAMP"))
    analyzed_at: Mapped[str | None] = mapped_column(String)
    context_tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    extra: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)
    public_source_summary: Mapped[str] = mapped_column(Text, nullable=False)

    input: Mapped[InputModel] = relationship(back_populates="source_occurrences")
    learning_observations: Mapped[list["LearningObservationModel"]] = relationship(
        back_populates="occurrence",
        cascade="all, delete-orphan",
    )


class AnalysisRunModel(RowAccessMixin, Base):
    __tablename__ = "analysis_runs"
    __table_args__ = (
        UniqueConstraint("input_id", "run_key", name="uq_analysis_runs_input_run"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    input_id: Mapped[int] = mapped_column(ForeignKey("inputs.id", ondelete="CASCADE"), nullable=False)
    run_key: Mapped[str] = mapped_column(String, nullable=False)
    analyzer: Mapped[str] = mapped_column(String, nullable=False)
    analyzer_version: Mapped[str] = mapped_column(String, nullable=False, default="")
    model: Mapped[str] = mapped_column(String, nullable=False, default="")
    prompt_version: Mapped[str] = mapped_column(String, nullable=False, default="")
    schema_version: Mapped[str] = mapped_column(String, nullable=False, default="")
    config_fingerprint: Mapped[str] = mapped_column(String, nullable=False, default="")
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[str | None] = mapped_column(String)
    finished_at: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False, server_default=sql_text("CURRENT_TIMESTAMP"))
    updated_at: Mapped[str] = mapped_column(String, nullable=False, server_default=sql_text("CURRENT_TIMESTAMP"))

    input: Mapped[InputModel] = relationship(back_populates="analysis_runs")
    candidate_issues: Mapped[list["CandidateIssueModel"]] = relationship(back_populates="analysis_run")
    learning_events: Mapped[list["LearningEventModel"]] = relationship(back_populates="analysis_run")


class CandidateIssueModel(RowAccessMixin, Base):
    __tablename__ = "candidate_issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    input_id: Mapped[int] = mapped_column(ForeignKey("inputs.id", ondelete="CASCADE"), nullable=False)
    analysis_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="SET NULL"),
    )
    rule_id: Mapped[str] = mapped_column(String, nullable=False)
    category: Mapped[str] = mapped_column(String, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    offset: Mapped[int] = mapped_column(Integer, nullable=False)
    length: Mapped[int] = mapped_column(Integer, nullable=False)
    replacements: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[str] = mapped_column(String, nullable=False, server_default=sql_text("CURRENT_TIMESTAMP"))

    input: Mapped[InputModel] = relationship(back_populates="candidate_issues")
    analysis_run: Mapped[AnalysisRunModel | None] = relationship(back_populates="candidate_issues")


class ErrorPatternModel(RowAccessMixin, Base):
    __tablename__ = "error_patterns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signature: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    pattern_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    issue_type: Mapped[str] = mapped_column(String, nullable=False)
    reusable_rule: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[int] = mapped_column(Integer, nullable=False)
    priority: Mapped[float] = mapped_column(Float, nullable=False)
    trigger_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    example_event_id: Mapped[int | None] = mapped_column(Integer)
    last_triggered_at: Mapped[str] = mapped_column(String, nullable=False)
    cooldown_until: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)

    learning_events: Mapped[list["LearningEventModel"]] = relationship(back_populates="pattern")
    learning_observations: Mapped[list["LearningObservationModel"]] = relationship(back_populates="pattern")
    practice_sessions: Mapped[list["PracticeSessionModel"]] = relationship(
        back_populates="pattern",
        cascade="all, delete-orphan",
    )


class LearningEventModel(RowAccessMixin, Base):
    __tablename__ = "learning_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    input_id: Mapped[int] = mapped_column(ForeignKey("inputs.id", ondelete="CASCADE"), nullable=False)
    analysis_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="SET NULL"),
    )
    pattern_id: Mapped[int | None] = mapped_column(ForeignKey("error_patterns.id", ondelete="SET NULL"))
    pattern_key: Mapped[str] = mapped_column(String, nullable=False)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    natural_text: Mapped[str] = mapped_column(Text, nullable=False)
    issue_type: Mapped[str] = mapped_column(String, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    reusable_rule: Mapped[str] = mapped_column(Text, nullable=False)
    similar_expressions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    practice_type: Mapped[str] = mapped_column(String, nullable=False)
    severity: Mapped[int] = mapped_column(Integer, nullable=False)
    review_priority: Mapped[float] = mapped_column(Float, nullable=False)
    output_markdown: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    output_anki: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    user_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reviewed_in_daily: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ignored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_summary: Mapped[str] = mapped_column(Text, nullable=False)
    generated_by: Mapped[str] = mapped_column(String, nullable=False)
    analyzed_at: Mapped[str] = mapped_column(String, nullable=False, server_default=sql_text("CURRENT_TIMESTAMP"))
    created_at: Mapped[str] = mapped_column(String, nullable=False, server_default=sql_text("CURRENT_TIMESTAMP"))

    input: Mapped[InputModel] = relationship(back_populates="learning_events")
    analysis_run: Mapped[AnalysisRunModel | None] = relationship(back_populates="learning_events")
    pattern: Mapped[ErrorPatternModel | None] = relationship(back_populates="learning_events")
    learning_observations: Mapped[list["LearningObservationModel"]] = relationship(
        back_populates="learning_event",
        cascade="all, delete-orphan",
    )


class LearningObservationModel(RowAccessMixin, Base):
    __tablename__ = "learning_observations"
    __table_args__ = (
        UniqueConstraint(
            "occurrence_id",
            "learning_event_id",
            name="uq_learning_observations_occurrence_event",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    occurrence_id: Mapped[int] = mapped_column(
        ForeignKey("source_occurrences.id", ondelete="CASCADE"),
        nullable=False,
    )
    learning_event_id: Mapped[int] = mapped_column(
        ForeignKey("learning_events.id", ondelete="CASCADE"),
        nullable=False,
    )
    pattern_id: Mapped[int | None] = mapped_column(
        ForeignKey("error_patterns.id", ondelete="SET NULL"),
    )
    occurred_at: Mapped[str] = mapped_column(String, nullable=False)
    reviewed_at: Mapped[str | None] = mapped_column(String)

    occurrence: Mapped[SourceOccurrenceModel] = relationship(back_populates="learning_observations")
    learning_event: Mapped[LearningEventModel] = relationship(back_populates="learning_observations")
    pattern: Mapped[ErrorPatternModel | None] = relationship(back_populates="learning_observations")


class ReviewStateModel(RowAccessMixin, Base):
    __tablename__ = "review_states"
    __table_args__ = (UniqueConstraint("object_type", "object_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    object_type: Mapped[str] = mapped_column(String, nullable=False)
    object_id: Mapped[int] = mapped_column(Integer, nullable=False)
    stability: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    difficulty: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    due_at: Mapped[str] = mapped_column(String, nullable=False)
    last_reviewed_at: Mapped[str | None] = mapped_column(String)
    last_result: Mapped[str | None] = mapped_column(String)
    lapse_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    scheduler_name: Mapped[str] = mapped_column(String, nullable=False, default="fsrs-6")
    fsrs_state: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    fsrs_step: Mapped[int | None] = mapped_column(Integer)


class ReviewHistoryModel(RowAccessMixin, Base):
    __tablename__ = "review_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    object_type: Mapped[str] = mapped_column(String, nullable=False)
    object_id: Mapped[int] = mapped_column(Integer, nullable=False)
    result: Mapped[str] = mapped_column(String, nullable=False)
    reviewed_at: Mapped[str] = mapped_column(String, nullable=False)
    next_due: Mapped[str] = mapped_column(String, nullable=False)


class PracticeSessionModel(RowAccessMixin, Base):
    __tablename__ = "practice_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pattern_id: Mapped[int] = mapped_column(ForeignKey("error_patterns.id", ondelete="CASCADE"), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    rounds: Mapped[int] = mapped_column(Integer, nullable=False)
    result: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False, server_default=sql_text("CURRENT_TIMESTAMP"))
    completed_at: Mapped[str | None] = mapped_column(String)

    pattern: Mapped[ErrorPatternModel] = relationship(back_populates="practice_sessions")


Index("idx_inputs_analyzed", InputModel.analyzed, InputModel.created_at)
Index("idx_occurrences_input_time", SourceOccurrenceModel.input_id, SourceOccurrenceModel.occurred_at)
Index("idx_analysis_runs_input_status", AnalysisRunModel.input_id, AnalysisRunModel.status)
Index("idx_events_pattern", LearningEventModel.pattern_id, LearningEventModel.created_at)
Index("idx_observations_pattern_time", LearningObservationModel.pattern_id, LearningObservationModel.occurred_at)
Index("idx_patterns_priority", ErrorPatternModel.priority.desc(), ErrorPatternModel.trigger_count.desc())
Index("idx_review_due", ReviewStateModel.object_type, ReviewStateModel.due_at)
