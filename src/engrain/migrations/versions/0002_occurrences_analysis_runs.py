"""separate source occurrences and analysis runs

Revision ID: 0002_occurrences_analysis
Revises: 0001_initial_schema
Create Date: 2026-07-10 00:00:00.000000
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from alembic import op
import sqlalchemy as sa


revision = "0002_occurrences_analysis"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


_PROVIDER_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}")


def upgrade() -> None:
    _disable_sqlite_foreign_keys()

    op.create_table(
        "source_occurrences",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("input_id", sa.Integer(), nullable=False),
        sa.Column("source_type", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("source_path", sa.String(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("source_key", sa.String(), nullable=False),
        sa.Column("occurred_at", sa.String(), nullable=False),
        sa.Column("ingested_at", sa.String(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("analyzed_at", sa.String()),
        sa.Column("context_tags", sa.JSON(), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("public_source_summary", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["input_id"], ["inputs.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("source_type", "source_key", name="uq_source_occurrences_source"),
    )
    op.create_index(
        "idx_occurrences_input_time",
        "source_occurrences",
        ["input_id", "occurred_at"],
    )

    op.create_table(
        "analysis_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("input_id", sa.Integer(), nullable=False),
        sa.Column("run_key", sa.String(), nullable=False),
        sa.Column("analyzer", sa.String(), nullable=False),
        sa.Column("analyzer_version", sa.String(), server_default="", nullable=False),
        sa.Column("model", sa.String(), server_default="", nullable=False),
        sa.Column("prompt_version", sa.String(), server_default="", nullable=False),
        sa.Column("schema_version", sa.String(), server_default="", nullable=False),
        sa.Column("config_fingerprint", sa.String(), server_default="", nullable=False),
        sa.Column("status", sa.String(), server_default="pending", nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("result_json", sa.JSON()),
        sa.Column("error", sa.Text()),
        sa.Column("started_at", sa.String()),
        sa.Column("finished_at", sa.String()),
        sa.Column("created_at", sa.String(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.String(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["input_id"], ["inputs.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("input_id", "run_key", name="uq_analysis_runs_input_run"),
    )
    op.create_index(
        "idx_analysis_runs_input_status",
        "analysis_runs",
        ["input_id", "status"],
    )

    with op.batch_alter_table("candidate_issues", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("analysis_run_id", sa.Integer()))
        batch_op.create_foreign_key(
            "fk_candidate_issues_analysis_run_id_analysis_runs",
            "analysis_runs",
            ["analysis_run_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("error_patterns", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("pattern_key", sa.String()))

    with op.batch_alter_table("learning_events", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("analysis_run_id", sa.Integer()))
        batch_op.add_column(sa.Column("pattern_key", sa.String()))
        batch_op.add_column(sa.Column("analyzed_at", sa.String()))
        batch_op.create_foreign_key(
            "fk_learning_events_analysis_run_id_analysis_runs",
            "analysis_runs",
            ["analysis_run_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.add_column(
        "review_states",
        sa.Column("scheduler_name", sa.String(), server_default="fsrs-6", nullable=False),
    )
    op.add_column(
        "review_states",
        sa.Column("fsrs_state", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column("review_states", sa.Column("fsrs_step", sa.Integer()))
    op.add_column("practice_sessions", sa.Column("completed_at", sa.String()))
    op.execute(
        sa.text(
            "UPDATE practice_sessions "
            "SET completed_at = created_at "
            "WHERE result IS NOT NULL"
        )
    )

    _backfill_occurrences_and_analysis_runs()
    _backfill_pattern_keys_and_events()

    with op.batch_alter_table("error_patterns", recreate="always") as batch_op:
        batch_op.alter_column("pattern_key", existing_type=sa.String(), nullable=False)
        batch_op.create_unique_constraint("uq_error_patterns_pattern_key", ["pattern_key"])

    with op.batch_alter_table("learning_events", recreate="always") as batch_op:
        batch_op.alter_column("pattern_key", existing_type=sa.String(), nullable=False)
        batch_op.alter_column(
            "analyzed_at",
            existing_type=sa.String(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        )

    op.create_table(
        "learning_observations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("occurrence_id", sa.Integer(), nullable=False),
        sa.Column("learning_event_id", sa.Integer(), nullable=False),
        sa.Column("pattern_id", sa.Integer()),
        sa.Column("occurred_at", sa.String(), nullable=False),
        sa.Column("reviewed_at", sa.String()),
        sa.ForeignKeyConstraint(["occurrence_id"], ["source_occurrences.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["learning_event_id"], ["learning_events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pattern_id"], ["error_patterns.id"], ondelete="SET NULL"),
        sa.UniqueConstraint(
            "occurrence_id",
            "learning_event_id",
            name="uq_learning_observations_occurrence_event",
        ),
    )
    op.create_index(
        "idx_observations_pattern_time",
        "learning_observations",
        ["pattern_id", "occurred_at"],
    )
    _backfill_observations_and_pattern_counts()


def downgrade() -> None:
    _disable_sqlite_foreign_keys()

    op.drop_index(
        "idx_observations_pattern_time",
        table_name="learning_observations",
        if_exists=True,
    )
    op.drop_table("learning_observations", if_exists=True)

    with op.batch_alter_table("candidate_issues", recreate="always") as batch_op:
        batch_op.drop_constraint(
            "fk_candidate_issues_analysis_run_id_analysis_runs",
            type_="foreignkey",
        )
        batch_op.drop_column("analysis_run_id")

    with op.batch_alter_table("learning_events", recreate="always") as batch_op:
        batch_op.drop_constraint(
            "fk_learning_events_analysis_run_id_analysis_runs",
            type_="foreignkey",
        )
        batch_op.drop_column("analyzed_at")
        batch_op.drop_column("pattern_key")
        batch_op.drop_column("analysis_run_id")

    with op.batch_alter_table("error_patterns", recreate="always") as batch_op:
        batch_op.drop_constraint("uq_error_patterns_pattern_key", type_="unique")
        batch_op.drop_column("pattern_key")

    op.drop_column("review_states", "fsrs_step")
    op.drop_column("review_states", "fsrs_state")
    op.drop_column("review_states", "scheduler_name")
    op.drop_column("practice_sessions", "completed_at")

    op.drop_index(
        "idx_analysis_runs_input_status",
        table_name="analysis_runs",
        if_exists=True,
    )
    op.drop_table("analysis_runs", if_exists=True)
    op.drop_index(
        "idx_occurrences_input_time",
        table_name="source_occurrences",
        if_exists=True,
    )
    op.drop_table("source_occurrences", if_exists=True)


def _backfill_occurrences_and_analysis_runs() -> None:
    connection = op.get_bind()
    metadata = sa.MetaData()
    inputs = sa.Table("inputs", metadata, autoload_with=connection)
    occurrences = sa.Table("source_occurrences", metadata, autoload_with=connection)
    runs = sa.Table("analysis_runs", metadata, autoload_with=connection)
    candidates = sa.Table("candidate_issues", metadata, autoload_with=connection)
    events = sa.Table("learning_events", metadata, autoload_with=connection)

    input_rows = connection.execute(sa.select(inputs).order_by(inputs.c.id)).mappings().all()
    candidate_stats = _analysis_stats(connection, candidates)
    event_stats = _analysis_stats(connection, events)

    occurrence_ids: dict[int, int] = {}
    seen_source_keys: set[tuple[str, str]] = set()

    for row in input_rows:
        input_id = int(row["id"])
        source_type = _string(row.get("source_type"))
        source_key = _source_key(row)
        source_identity = (source_type, source_key)
        if source_identity in seen_source_keys:
            source_key = _legacy_collision_source_key(source_key, input_id)
            source_identity = (source_type, source_key)
        seen_source_keys.add(source_identity)
        occurred_at = _string(row.get("created_at")) or _string(row.get("inserted_at")) or _utc_now()
        ingested_at = _string(row.get("inserted_at")) or occurred_at
        occurrence_result = connection.execute(
            occurrences.insert().values(
                input_id=input_id,
                source_type=source_type,
                source_id=_string(row.get("source_id")),
                source_path=_string(row.get("source_path")),
                session_id=_string(row.get("session_id")),
                source_key=source_key,
                occurred_at=occurred_at,
                ingested_at=ingested_at,
                analyzed_at=None,
                context_tags=row.get("context_tags") or [],
                metadata=row.get("metadata") or {},
                public_source_summary=_public_source_summary(row),
            )
        )
        occurrence_ids[input_id] = int(occurrence_result.inserted_primary_key[0])

        candidate_stat = candidate_stats.get(input_id, _empty_stats())
        event_stat = event_stats.get(input_id, _empty_stats())
        analyzed = bool(row.get("analyzed"))
        if not analyzed and not candidate_stat["count"] and not event_stat["count"]:
            continue

        timestamps = [
            value
            for value in (
                candidate_stat["first_at"],
                candidate_stat["last_at"],
                event_stat["first_at"],
                event_stat["last_at"],
                ingested_at,
            )
            if value
        ]
        started_at = min(timestamps) if timestamps else ingested_at
        finished_at = max(timestamps) if analyzed and timestamps else None
        analyzer_names = _analyzers_for_input(connection, events, input_id)
        analyzer = analyzer_names[0] if len(analyzer_names) == 1 else "legacy"
        status = "succeeded" if analyzed else "incomplete"
        error = None if analyzed else "Migrated from an incomplete 0001 analysis"
        run_result = connection.execute(
            runs.insert().values(
                input_id=input_id,
                run_key="legacy-0001",
                analyzer=analyzer,
                analyzer_version="legacy-0001",
                model="",
                prompt_version="legacy-0001",
                schema_version="0001",
                config_fingerprint="",
                status=status,
                attempt_count=1,
                result_json={
                    "migrated_from": "0001_initial_schema",
                    "candidate_count": candidate_stat["count"],
                    "event_count": event_stat["count"],
                },
                error=error,
                started_at=started_at,
                finished_at=finished_at,
                created_at=ingested_at,
                updated_at=finished_at or ingested_at,
            )
        )
        run_id = int(run_result.inserted_primary_key[0])
        connection.execute(
            candidates.update().where(candidates.c.input_id == input_id).values(analysis_run_id=run_id)
        )
        connection.execute(
            events.update().where(events.c.input_id == input_id).values(analysis_run_id=run_id)
        )
        if finished_at:
            connection.execute(
                occurrences.update()
                .where(occurrences.c.id == occurrence_ids[input_id])
                .values(analyzed_at=finished_at)
            )


def _backfill_pattern_keys_and_events() -> None:
    connection = op.get_bind()
    metadata = sa.MetaData()
    patterns = sa.Table("error_patterns", metadata, autoload_with=connection)
    events = sa.Table("learning_events", metadata, autoload_with=connection)

    pattern_keys: dict[int, str] = {}
    pattern_rows = connection.execute(sa.select(patterns).order_by(patterns.c.id)).mappings().all()
    for row in pattern_rows:
        pattern_id = int(row["id"])
        pattern_key = _legacy_pattern_key(_string(row.get("signature")))
        pattern_keys[pattern_id] = pattern_key
        connection.execute(
            patterns.update().where(patterns.c.id == pattern_id).values(pattern_key=pattern_key)
        )

    event_rows = connection.execute(sa.select(events).order_by(events.c.id)).mappings().all()
    for row in event_rows:
        pattern_id = row.get("pattern_id")
        if pattern_id is not None and int(pattern_id) in pattern_keys:
            pattern_key = pattern_keys[int(pattern_id)]
        else:
            legacy_signature = _legacy_event_signature(row)
            pattern_key = _legacy_pattern_key(legacy_signature)
        analyzed_at = _string(row.get("created_at")) or _utc_now()
        connection.execute(
            events.update()
            .where(events.c.id == int(row["id"]))
            .values(pattern_key=pattern_key, analyzed_at=analyzed_at)
        )


def _backfill_observations_and_pattern_counts() -> None:
    connection = op.get_bind()
    metadata = sa.MetaData()
    occurrences = sa.Table("source_occurrences", metadata, autoload_with=connection)
    events = sa.Table("learning_events", metadata, autoload_with=connection)
    observations = sa.Table("learning_observations", metadata, autoload_with=connection)
    patterns = sa.Table("error_patterns", metadata, autoload_with=connection)

    occurrence_by_input = {
        int(row.input_id): (int(row.id), _string(row.occurred_at))
        for row in connection.execute(
            sa.select(occurrences.c.id, occurrences.c.input_id, occurrences.c.occurred_at)
        )
    }
    event_rows = connection.execute(sa.select(events).order_by(events.c.id)).mappings().all()
    for row in event_rows:
        occurrence = occurrence_by_input.get(int(row["input_id"]))
        if occurrence is None:
            continue
        occurrence_id, occurred_at = occurrence
        reviewed_at = _string(row.get("created_at")) if bool(row.get("reviewed_in_daily")) else None
        connection.execute(
            observations.insert().values(
                occurrence_id=occurrence_id,
                learning_event_id=int(row["id"]),
                pattern_id=row.get("pattern_id"),
                occurred_at=occurred_at,
                reviewed_at=reviewed_at,
            )
        )

    stats = {
        int(row.pattern_id): (int(row.trigger_count), _string(row.last_triggered_at))
        for row in connection.execute(
            sa.select(
                observations.c.pattern_id,
                sa.func.count(observations.c.id).label("trigger_count"),
                sa.func.max(observations.c.occurred_at).label("last_triggered_at"),
            )
            .where(observations.c.pattern_id.is_not(None))
            .group_by(observations.c.pattern_id)
        )
    }
    pattern_rows = connection.execute(sa.select(patterns)).mappings().all()
    for row in pattern_rows:
        pattern_id = int(row["id"])
        trigger_count, last_triggered_at = stats.get(
            pattern_id,
            (0, _string(row.get("last_triggered_at")) or _string(row.get("created_at")) or _utc_now()),
        )
        connection.execute(
            patterns.update()
            .where(patterns.c.id == pattern_id)
            .values(trigger_count=trigger_count, last_triggered_at=last_triggered_at)
        )


def _analysis_stats(connection: sa.Connection, table: sa.Table) -> dict[int, dict[str, Any]]:
    rows = connection.execute(
        sa.select(
            table.c.input_id,
            sa.func.count(table.c.id).label("row_count"),
            sa.func.min(table.c.created_at).label("first_at"),
            sa.func.max(table.c.created_at).label("last_at"),
        ).group_by(table.c.input_id)
    )
    return {
        int(row.input_id): {
            "count": int(row.row_count),
            "first_at": _string(row.first_at) or None,
            "last_at": _string(row.last_at) or None,
        }
        for row in rows
    }


def _empty_stats() -> dict[str, Any]:
    return {"count": 0, "first_at": None, "last_at": None}


def _analyzers_for_input(connection: sa.Connection, events: sa.Table, input_id: int) -> list[str]:
    rows = connection.execute(
        sa.select(events.c.generated_by)
        .where(events.c.input_id == input_id)
        .distinct()
        .order_by(events.c.generated_by)
    )
    return [value for row in rows if (value := _string(row.generated_by))]


def _source_key(row: Mapping[str, Any]) -> str:
    session_id = _string(row.get("session_id"))
    source_id = _string(row.get("source_id"))
    identity_parts = [_string(row.get("source_type")), session_id, source_id]
    if not session_id and not source_id:
        identity_parts.append(_string(row.get("source_path")))
    identity = "\x1f".join(identity_parts)
    return hashlib.sha256(f"engrain-source-key-v2\x1f{identity}".encode("utf-8")).hexdigest()


def _legacy_collision_source_key(source_key: str, input_id: int) -> str:
    identity = f"engrain-source-key-v2-legacy-collision\x1f{source_key}\x1f{input_id}"
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _public_source_summary(row: Mapping[str, Any]) -> str:
    source_type = _string(row.get("source_type"))
    provider = source_type.casefold() if _PROVIDER_RE.fullmatch(source_type) else "source"
    session_id = _string(row.get("session_id"))
    source_id = _string(row.get("source_id"))
    identity_parts = [source_type, session_id, source_id]
    if not session_id and not source_id:
        identity_parts.append(_string(row.get("source_path")))
    identity = "\x1f".join(identity_parts)
    fingerprint = hashlib.sha256(f"engrain-public-source-v1\x1f{identity}".encode("utf-8")).hexdigest()
    return f"{provider}#{fingerprint[:16]}"


def _legacy_pattern_key(signature: str) -> str:
    fingerprint = hashlib.sha256(signature.encode("utf-8")).hexdigest()
    return f"legacy:{fingerprint}"


def _legacy_event_signature(row: Mapping[str, Any]) -> str:
    issue_type = " ".join(_string(row.get("issue_type")).casefold().strip().split())
    rule = " ".join(_string(row.get("reusable_rule")).casefold().strip().split())
    return f"{issue_type}::{rule}"


def _disable_sqlite_foreign_keys() -> None:
    connection = op.get_bind()
    if connection.dialect.name != "sqlite":
        return
    with op.get_context().autocommit_block():
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")


def _string(value: object) -> str:
    if value is None:
        return ""
    return str(value)


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()
