"""034_platform_copilot

新增平台可配置交互式 Copilot 三张表：copilot_configs、copilot_sessions、copilot_messages。

Revision ID: a7b8c9d0e1f2
Revises: f6a1c3d5e7b9
Create Date: 2026-12-17 15:30:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "a7b8c9d0e1f2"
down_revision = "f6a1c3d5e7b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "copilot_configs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "modules",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("sample_limit", sa.Integer(), server_default=sa.text("20"), nullable=False),
        sa.Column("max_steps", sa.Integer(), server_default=sa.text("6"), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("sample_limit >= 5 AND sample_limit <= 50", name="sample_limit_range"),
        sa.CheckConstraint("max_steps >= 1 AND max_steps <= 10", name="max_steps_range"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uk_copilot_configs_user_id", "copilot_configs", ["user_id"], unique=True)

    op.create_table(
        "copilot_sessions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("scope_type", sa.String(length=40), nullable=False),
        sa.Column("scope_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "scope_type IN ('cleaning_datasource', 'rag_run')",
            name="scope_type_valid",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uk_copilot_sessions_user_scope",
        "copilot_sessions",
        ["user_id", "scope_type", "scope_id"],
        unique=True,
    )
    op.create_index("idx_copilot_sessions_updated", "copilot_sessions", ["updated_at"])

    op.create_table(
        "copilot_messages",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "tool_calls",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "citations",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "action_cards",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "token_usage",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="role_valid"),
        sa.ForeignKeyConstraint(["session_id"], ["copilot_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_copilot_messages_session_created",
        "copilot_messages",
        ["session_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_copilot_messages_session_created", table_name="copilot_messages")
    op.drop_table("copilot_messages")
    op.drop_index("idx_copilot_sessions_updated", table_name="copilot_sessions")
    op.drop_index("uk_copilot_sessions_user_scope", table_name="copilot_sessions")
    op.drop_table("copilot_sessions")
    op.drop_index("uk_copilot_configs_user_id", table_name="copilot_configs")
    op.drop_table("copilot_configs")
