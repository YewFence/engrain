"""initial schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-05-06 00:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "inputs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source_type", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("source_path", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("context_tags", sa.JSON(), nullable=False),
        sa.Column("desensitized", sa.Boolean(), nullable=False),
        sa.Column("analyzed", sa.Boolean(), nullable=False),
        sa.Column("content_hash", sa.String(), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("inserted_at", sa.String(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.UniqueConstraint("content_hash"),
        if_not_exists=True,
    )
    op.create_index("idx_inputs_analyzed", "inputs", ["analyzed", "created_at"], if_not_exists=True)

    op.create_table(
        "candidate_issues",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("input_id", sa.Integer(), nullable=False),
        sa.Column("rule_id", sa.String(), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("offset", sa.Integer(), nullable=False),
        sa.Column("length", sa.Integer(), nullable=False),
        sa.Column("replacements", sa.JSON(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("raw_payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["input_id"], ["inputs.id"], ondelete="CASCADE"),
        if_not_exists=True,
    )

    op.create_table(
        "error_patterns",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("signature", sa.String(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("issue_type", sa.String(), nullable=False),
        sa.Column("reusable_rule", sa.Text(), nullable=False),
        sa.Column("severity", sa.Integer(), nullable=False),
        sa.Column("priority", sa.Float(), nullable=False),
        sa.Column("trigger_count", sa.Integer(), nullable=False),
        sa.Column("example_event_id", sa.Integer()),
        sa.Column("last_triggered_at", sa.String(), nullable=False),
        sa.Column("cooldown_until", sa.String()),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.UniqueConstraint("signature"),
        if_not_exists=True,
    )
    op.create_index(
        "idx_patterns_priority",
        "error_patterns",
        [sa.text("priority DESC"), sa.text("trigger_count DESC")],
        if_not_exists=True,
    )

    op.create_table(
        "learning_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("input_id", sa.Integer(), nullable=False),
        sa.Column("pattern_id", sa.Integer()),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("natural_text", sa.Text(), nullable=False),
        sa.Column("issue_type", sa.String(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("reusable_rule", sa.Text(), nullable=False),
        sa.Column("similar_expressions", sa.JSON(), nullable=False),
        sa.Column("practice_type", sa.String(), nullable=False),
        sa.Column("severity", sa.Integer(), nullable=False),
        sa.Column("review_priority", sa.Float(), nullable=False),
        sa.Column("output_markdown", sa.Boolean(), nullable=False),
        sa.Column("output_anki", sa.Boolean(), nullable=False),
        sa.Column("user_confirmed", sa.Boolean(), nullable=False),
        sa.Column("reviewed_in_daily", sa.Boolean(), nullable=False),
        sa.Column("ignored", sa.Boolean(), nullable=False),
        sa.Column("source_summary", sa.Text(), nullable=False),
        sa.Column("generated_by", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["input_id"], ["inputs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pattern_id"], ["error_patterns.id"], ondelete="SET NULL"),
        if_not_exists=True,
    )
    op.create_index("idx_events_pattern", "learning_events", ["pattern_id", "created_at"], if_not_exists=True)

    op.create_table(
        "review_states",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("object_type", sa.String(), nullable=False),
        sa.Column("object_id", sa.Integer(), nullable=False),
        sa.Column("stability", sa.Float(), nullable=False),
        sa.Column("difficulty", sa.Float(), nullable=False),
        sa.Column("due_at", sa.String(), nullable=False),
        sa.Column("last_reviewed_at", sa.String()),
        sa.Column("last_result", sa.String()),
        sa.Column("lapse_count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("object_type", "object_id"),
        if_not_exists=True,
    )
    op.create_index("idx_review_due", "review_states", ["object_type", "due_at"], if_not_exists=True)

    op.create_table(
        "review_history",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("object_type", sa.String(), nullable=False),
        sa.Column("object_id", sa.Integer(), nullable=False),
        sa.Column("result", sa.String(), nullable=False),
        sa.Column("reviewed_at", sa.String(), nullable=False),
        sa.Column("next_due", sa.String(), nullable=False),
        if_not_exists=True,
    )

    op.create_table(
        "practice_sessions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("pattern_id", sa.Integer(), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("rounds", sa.Integer(), nullable=False),
        sa.Column("result", sa.String()),
        sa.Column("created_at", sa.String(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["pattern_id"], ["error_patterns.id"], ondelete="CASCADE"),
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_table("practice_sessions", if_exists=True)
    op.drop_table("review_history", if_exists=True)
    op.drop_index("idx_review_due", table_name="review_states", if_exists=True)
    op.drop_table("review_states", if_exists=True)
    op.drop_index("idx_events_pattern", table_name="learning_events", if_exists=True)
    op.drop_table("learning_events", if_exists=True)
    op.drop_index("idx_patterns_priority", table_name="error_patterns", if_exists=True)
    op.drop_table("error_patterns", if_exists=True)
    op.drop_table("candidate_issues", if_exists=True)
    op.drop_index("idx_inputs_analyzed", table_name="inputs", if_exists=True)
    op.drop_table("inputs", if_exists=True)
