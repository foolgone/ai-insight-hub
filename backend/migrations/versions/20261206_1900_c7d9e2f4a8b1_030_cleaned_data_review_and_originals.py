"""030_cleaned_data_review_and_originals

为 cleaned_data 增加人工质量校验工作台字段（review_status / reviewed_by / reviewed_at / review_note）
与清洗脱敏前后对比字段（original_user_message / original_ai_response）。

Revision ID: c7d9e2f4a8b1
Revises: a2b8c4d6e0f1
Create Date: 2026-12-06 19:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "c7d9e2f4a8b1"
down_revision = "a2b8c4d6e0f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cleaned_data",
        sa.Column(
            "review_status",
            sa.String(length=20),
            nullable=False,
            server_default="pending",
        ),
    )
    op.add_column(
        "cleaned_data",
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("cleaned_data", sa.Column("reviewed_at", sa.DateTime(), nullable=True))
    op.add_column("cleaned_data", sa.Column("review_note", sa.Text(), nullable=True))
    op.add_column("cleaned_data", sa.Column("original_user_message", sa.Text(), nullable=True))
    op.add_column("cleaned_data", sa.Column("original_ai_response", sa.Text(), nullable=True))

    op.create_foreign_key(
        "fk_cleaned_data_reviewed_by_users",
        "cleaned_data",
        "users",
        ["reviewed_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "idx_cleaned_data_review_status",
        "cleaned_data",
        ["datasource_id", "review_status"],
    )


def downgrade() -> None:
    op.drop_index("idx_cleaned_data_review_status", table_name="cleaned_data")
    op.drop_constraint("fk_cleaned_data_reviewed_by_users", "cleaned_data", type_="foreignkey")
    op.drop_column("cleaned_data", "original_ai_response")
    op.drop_column("cleaned_data", "original_user_message")
    op.drop_column("cleaned_data", "review_note")
    op.drop_column("cleaned_data", "reviewed_at")
    op.drop_column("cleaned_data", "reviewed_by")
    op.drop_column("cleaned_data", "review_status")
