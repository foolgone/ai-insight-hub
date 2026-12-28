"""036_perf_indexes

为高频过滤与聚合路径补齐 7 个缺失复合索引（均使用 IF NOT EXISTS 保证幂等）。

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-12-27 18:00:00.000000
"""
from __future__ import annotations

from alembic import op

revision = "c9d0e1f2a3b4"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None

_INDEXES: tuple[tuple[str, str, str], ...] = (
    (
        "idx_cleaned_data_ds_review_score",
        "cleaned_data",
        "(datasource_id, review_status, quality_score DESC)",
    ),
    (
        "idx_cleaned_data_ds_created",
        "cleaned_data",
        "(datasource_id, created_at DESC)",
    ),
    (
        "idx_analysis_results_ds_type_created",
        "analysis_results",
        "(datasource_id, analysis_type, created_at DESC)",
    ),
    (
        "idx_knowledge_base_ds_status_freq",
        "knowledge_base",
        "(datasource_id, status, frequency DESC)",
    ),
    (
        "idx_rag_eval_results_run_item_metric",
        "rag_evaluation_results",
        "(run_id, dataset_item_id, metric_name)",
    ),
    (
        "idx_rag_traces_user_created",
        "rag_traces",
        "(user_id, created_at DESC)",
    ),
    (
        "idx_tasks_ds_type_status",
        "tasks",
        "(datasource_id, task_type, status)",
    ),
)


def upgrade() -> None:
    bind = op.get_bind()
    for name, table, cols in _INDEXES:
        bind.exec_driver_sql(f"CREATE INDEX IF NOT EXISTS {name} ON {table} {cols}")


def downgrade() -> None:
    bind = op.get_bind()
    for name, _table, _cols in reversed(_INDEXES):
        bind.exec_driver_sql(f"DROP INDEX IF EXISTS {name}")
