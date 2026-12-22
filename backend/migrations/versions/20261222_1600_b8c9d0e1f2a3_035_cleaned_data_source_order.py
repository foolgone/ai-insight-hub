"""035_cleaned_data_source_order

为 cleaned_data 增加 source_order 字段及索引，用于按原始顺序（对话/录音转写/文本）排序与历史数据回填。

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-22 16:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cleaned_data", sa.Column("source_order", sa.Integer(), nullable=True))
    op.create_index(
        "idx_cleaned_data_source_order",
        "cleaned_data",
        ["datasource_id", "raw_data_id", "source_order"],
    )
    op.get_bind().exec_driver_sql(
        """
        UPDATE cleaned_data
        SET source_order = CASE
            WHEN metadata->>'source_dialogue_id' ~ '^[0-9]{1,9}$'
                THEN (metadata->>'source_dialogue_id')::integer
            WHEN metadata->>'source_dialogue_id' ~ '^(asr|qa)-([0-9]{1,9})$'
                THEN substring(metadata->>'source_dialogue_id' FROM '([0-9]{1,9})$')::integer
            WHEN metadata->>'source_dialogue_id' ~ '([0-9]{1,9})$'
                THEN substring(metadata->>'source_dialogue_id' FROM '([0-9]{1,9})$')::integer
            ELSE NULL
        END
        WHERE source_order IS NULL
          AND metadata IS NOT NULL
          AND metadata ? 'source_dialogue_id'
        """
    )


def downgrade() -> None:
    op.drop_index("idx_cleaned_data_source_order", table_name="cleaned_data")
    op.drop_column("cleaned_data", "source_order")
