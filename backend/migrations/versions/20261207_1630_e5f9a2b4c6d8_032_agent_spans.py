"""032_agent_spans

新增 agent_spans 表：支撑 Agent 监控与全链路 Trace 瀑布图（Phase 3A）。

Revision ID: e5f9a2b4c6d8
Revises: d4e8f1a2b3c5
Create Date: 2026-12-07 16:30:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "e5f9a2b4c6d8"
down_revision = "d4e8f1a2b3c5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_spans",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("trace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("span_id", sa.String(length=32), nullable=False),
        sa.Column("parent_span_id", sa.String(length=32), nullable=True),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("rag_trace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("datasource_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("span_kind", sa.String(length=24), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("agent_name", sa.String(length=64), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'ok'"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("ended_at", sa.DateTime(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("input_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "cost_usd",
            sa.Numeric(precision=12, scale=8),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "attributes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("input_payload", sa.Text(), nullable=True),
        sa.Column("output_payload", sa.Text(), nullable=True),
        sa.Column(
            "payload_captured",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "payload_truncated",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("error_type", sa.String(length=120), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["datasource_id"], ["data_sources.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "span_kind IN ('workflow', 'agent', 'retrieval', 'llm', 'tool')",
            name="agent_span_kind_valid",
        ),
        sa.CheckConstraint(
            "status IN ('ok', 'error', 'cancelled')",
            name="agent_span_status_valid",
        ),
    )
    op.create_index(
        "uk_agent_spans_trace_span",
        "agent_spans",
        ["trace_id", "span_id"],
        unique=True,
    )
    op.create_index(
        "idx_agent_spans_root_user_started",
        "agent_spans",
        ["user_id", "started_at"],
        unique=False,
        postgresql_where=sa.text("parent_span_id IS NULL"),
    )
    op.create_index(
        "idx_agent_spans_trace_started",
        "agent_spans",
        ["trace_id", "started_at"],
        unique=False,
    )
    op.create_index(
        "idx_agent_spans_rag_trace_id",
        "agent_spans",
        ["rag_trace_id"],
        unique=False,
        postgresql_where=sa.text("rag_trace_id IS NOT NULL"),
    )
    op.create_index(
        "idx_agent_spans_agent_status_started",
        "agent_spans",
        ["agent_name", "status", "started_at"],
        unique=False,
    )
    op.create_index(
        "idx_agent_spans_task_id",
        "agent_spans",
        ["task_id"],
        unique=False,
    )
    op.create_index(
        "idx_agent_spans_created_at",
        "agent_spans",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_agent_spans_created_at", table_name="agent_spans")
    op.drop_index("idx_agent_spans_task_id", table_name="agent_spans")
    op.drop_index("idx_agent_spans_agent_status_started", table_name="agent_spans")
    op.drop_index("idx_agent_spans_rag_trace_id", table_name="agent_spans")
    op.drop_index("idx_agent_spans_trace_started", table_name="agent_spans")
    op.drop_index("idx_agent_spans_root_user_started", table_name="agent_spans")
    op.drop_index("uk_agent_spans_trace_span", table_name="agent_spans")
    op.drop_table("agent_spans")
