"""033_rag_targets_and_external_context

新增 rag_targets 表，扩展 rag_traces.context_source、rag_evaluation_runs.target_id
与 rag_case_reviews.symptom_tag（Phase 4 1A）。

Revision ID: f6a1c3d5e7b9
Revises: e5f9a2b4c6d8
Create Date: 2026-12-10 21:45:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f6a1c3d5e7b9"
down_revision = "e5f9a2b4c6d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rag_targets",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "env_tag",
            sa.String(length=20),
            server_default=sa.text("'staging'"),
            nullable=False,
        ),
        sa.Column(
            "preset_type",
            sa.String(length=32),
            server_default=sa.text("'custom'"),
            nullable=False,
        ),
        sa.Column("endpoint_url", sa.String(length=500), nullable=False),
        sa.Column(
            "http_method",
            sa.String(length=10),
            server_default=sa.text("'POST'"),
            nullable=False,
        ),
        sa.Column("encrypted_headers", sa.Text(), nullable=True),
        sa.Column(
            "header_keys_preview",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "request_template",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text('\'{"query": "{{query}}"}\'::jsonb'),
            nullable=False,
        ),
        sa.Column(
            "response_format",
            sa.String(length=16),
            server_default=sa.text("'json'"),
            nullable=False,
        ),
        sa.Column(
            "answer_path",
            sa.String(length=200),
            server_default=sa.text("'answer'"),
            nullable=False,
        ),
        sa.Column("contexts_path", sa.String(length=200), nullable=True),
        sa.Column(
            "context_field_map",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("sse_event_filter", sa.String(length=64), nullable=True),
        sa.Column(
            "timeout_seconds",
            sa.Float(),
            server_default=sa.text("30.0"),
            nullable=False,
        ),
        sa.Column(
            "max_retries",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column(
            "detected_capability",
            sa.String(length=20),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
        sa.Column("last_tested_at", sa.DateTime(), nullable=True),
        sa.Column("last_test_status", sa.String(length=20), nullable=True),
        sa.Column("last_test_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "env_tag IN ('dev', 'staging', 'production')",
            name="rag_target_env_tag_valid",
        ),
        sa.CheckConstraint(
            "preset_type IN ('custom', 'dify', 'fastgpt', 'weknora', 'openai_compatible')",
            name="rag_target_preset_type_valid",
        ),
        sa.CheckConstraint(
            "http_method IN ('POST', 'GET')",
            name="rag_target_http_method_valid",
        ),
        sa.CheckConstraint(
            "response_format IN ('json', 'sse')",
            name="rag_target_response_format_valid",
        ),
        sa.CheckConstraint(
            "detected_capability IN ('unknown', 'blackbox', 'graybox')",
            name="rag_target_capability_valid",
        ),
    )
    op.create_index("uk_rag_targets_user_name", "rag_targets", ["user_id", "name"], unique=True)
    op.create_index(
        "idx_rag_targets_user_created", "rag_targets", ["user_id", "created_at"], unique=False
    )

    op.drop_constraint("rag_trace_context_source_valid", "rag_traces", type_="check")
    op.create_check_constraint(
        "rag_trace_context_source_valid",
        "rag_traces",
        "context_source IN ('hybrid_search', 'agent_chat', 'external_http', 'byo_trace', 'none')",
    )

    op.add_column(
        "rag_evaluation_runs",
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_rag_evaluation_runs_target_id",
        "rag_evaluation_runs",
        "rag_targets",
        ["target_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "idx_rag_evaluation_runs_target_id",
        "rag_evaluation_runs",
        ["target_id"],
        unique=False,
    )

    op.add_column(
        "rag_case_reviews",
        sa.Column("symptom_tag", sa.String(length=40), nullable=True),
    )
    op.create_check_constraint(
        "rag_case_review_symptom_tag_valid",
        "rag_case_reviews",
        "symptom_tag IS NULL OR symptom_tag IN "
        "('fact_error_or_fabrication', 'missing_condition', 'missed_abstention', "
        "'false_abstention', 'off_topic', 'self_contradiction', 'policy_violation')",
    )


def downgrade() -> None:
    op.drop_constraint("rag_case_review_symptom_tag_valid", "rag_case_reviews", type_="check")
    op.drop_column("rag_case_reviews", "symptom_tag")

    op.drop_index("idx_rag_evaluation_runs_target_id", table_name="rag_evaluation_runs")
    op.drop_constraint(
        "fk_rag_evaluation_runs_target_id", "rag_evaluation_runs", type_="foreignkey"
    )
    op.drop_column("rag_evaluation_runs", "target_id")

    op.drop_constraint("rag_trace_context_source_valid", "rag_traces", type_="check")
    op.create_check_constraint(
        "rag_trace_context_source_valid",
        "rag_traces",
        "context_source IN ('hybrid_search', 'agent_chat', 'none')",
    )

    op.drop_index("idx_rag_targets_user_created", table_name="rag_targets")
    op.drop_index("uk_rag_targets_user_name", table_name="rag_targets")
    op.drop_table("rag_targets")
