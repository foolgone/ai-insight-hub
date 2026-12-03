"""P2-2：为 rag_evaluation_runs.dataset_id 补充索引，加速按数据集筛选评测记录。

Revision ID: e5b2c8d1a4f7
Revises: d4e7a9c2f1b8
Create Date: 2026-12-03 10:55:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "e5b2c8d1a4f7"
down_revision: Union[str, None] = "d4e7a9c2f1b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "idx_rag_evaluation_runs_dataset_id",
        "rag_evaluation_runs",
        ["dataset_id"],
        unique=False,
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index(
        "idx_rag_evaluation_runs_dataset_id",
        table_name="rag_evaluation_runs",
        if_exists=True,
    )
