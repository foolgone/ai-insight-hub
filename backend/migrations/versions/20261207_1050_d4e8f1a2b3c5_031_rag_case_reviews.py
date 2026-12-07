"""031_rag_case_reviews

新增 rag_case_reviews 表：支持 RAG 评测 Case 人工复核、Badcase 根因归因与反哺知识库盲区。

Revision ID: d4e8f1a2b3c5
Revises: c7d9e2f4a8b1
Create Date: 2026-12-07 10:50:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d4e8f1a2b3c5"
down_revision = "c7d9e2f4a8b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rag_case_reviews",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("dataset_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "verdict",
            sa.String(length=20),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("root_cause", sa.String(length=32), nullable=True),
        sa.Column("human_score", sa.Float(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("promoted_gap_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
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
        sa.ForeignKeyConstraint(["run_id"], ["rag_evaluation_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["dataset_item_id"], ["qa_dataset_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "verdict IN ('pending', 'pass', 'fail')",
            name="rag_case_review_verdict_valid",
        ),
        sa.CheckConstraint(
            "root_cause IS NULL OR root_cause IN "
            "('retrieval_miss', 'ranking_low', 'hallucination', 'kb_gap', 'judge_error', 'other')",
            name="rag_case_review_root_cause_valid",
        ),
        sa.CheckConstraint(
            "human_score IS NULL OR (human_score >= 0 AND human_score <= 1)",
            name="rag_case_review_score_range",
        ),
    )
    op.create_index(
        "uk_rag_case_reviews_run_item",
        "rag_case_reviews",
        ["run_id", "dataset_item_id"],
        unique=True,
    )
    op.create_index(
        "idx_rag_case_reviews_run_verdict",
        "rag_case_reviews",
        ["run_id", "verdict"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_rag_case_reviews_run_verdict", table_name="rag_case_reviews")
    op.drop_index("uk_rag_case_reviews_run_item", table_name="rag_case_reviews")
    op.drop_table("rag_case_reviews")
