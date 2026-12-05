"""028 移除多租户与 B2B 组织层级，还原为纯单用户模型。

变更：
- 删除全部业务表与平台日志表上的 ``tenant_id`` 索引、外键及列；
- 删除 ``tenants`` 表；
- ``users.role`` 还原为 ``('admin', 'user', 'viewer')``（``platform_admin`` / ``tenant_admin`` 归并为 ``admin``）。

Revision ID: 9c4e2a1b7f03
Revises: e5b2c8d1a4f7
Create Date: 2026-12-05 18:00:00+08:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9c4e2a1b7f03"
down_revision: Union[str, None] = "e5b2c8d1a4f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_TENANT_ID = "00000000-0000-0000-0000-000000000001"
PLATFORM_TENANT_ID = "00000000-0000-0000-0000-000000000002"

BUSINESS_TABLES = [
    "users",
    "data_sources",
    "raw_data",
    "cleaned_data",
    "analysis_results",
    "knowledge_base",
    "knowledge_gaps",
    "tasks",
    "reports",
    "qa_datasets",
    "qa_dataset_versions",
    "qa_dataset_items",
    "rag_traces",
    "rag_evaluation_runs",
    "rag_evaluation_results",
]
NULLABLE_TENANT_TABLES = ["audit_logs", "audit_outbox", "llm_calls"]
ALL_TENANT_TABLES = [*BUSINESS_TABLES, *NULLABLE_TENANT_TABLES]

TENANT_INDEXES = [
    ("idx_users_tenant_created", "users", ["tenant_id", "created_at"]),
    ("idx_data_sources_tenant_user", "data_sources", ["tenant_id", "user_id"]),
    ("idx_data_sources_tenant_created", "data_sources", ["tenant_id", "created_at"]),
    ("idx_raw_data_tenant_datasource", "raw_data", ["tenant_id", "datasource_id"]),
    ("idx_cleaned_data_tenant_datasource", "cleaned_data", ["tenant_id", "datasource_id"]),
    (
        "idx_analysis_results_tenant_datasource",
        "analysis_results",
        ["tenant_id", "datasource_id"],
    ),
    ("idx_knowledge_base_tenant_datasource", "knowledge_base", ["tenant_id", "datasource_id"]),
    ("idx_knowledge_gaps_tenant_datasource", "knowledge_gaps", ["tenant_id", "datasource_id"]),
    ("idx_tasks_tenant_user_created", "tasks", ["tenant_id", "user_id", "created_at"]),
    ("idx_tasks_tenant_status", "tasks", ["tenant_id", "status"]),
    (
        "idx_reports_tenant_datasource_created",
        "reports",
        ["tenant_id", "datasource_id", "created_at"],
    ),
    ("idx_reports_tenant_user", "reports", ["tenant_id", "user_id"]),
    ("idx_qa_datasets_tenant_user", "qa_datasets", ["tenant_id", "user_id"]),
    ("idx_qa_dataset_versions_tenant_dataset", "qa_dataset_versions", ["tenant_id", "dataset_id"]),
    ("idx_qa_dataset_items_tenant_version", "qa_dataset_items", ["tenant_id", "version_id"]),
    ("idx_rag_traces_tenant_user_created", "rag_traces", ["tenant_id", "user_id", "created_at"]),
    (
        "idx_rag_evaluation_runs_tenant_user_created",
        "rag_evaluation_runs",
        ["tenant_id", "user_id", "created_at"],
    ),
    ("idx_rag_evaluation_runs_tenant_status", "rag_evaluation_runs", ["tenant_id", "status"]),
    ("idx_rag_evaluation_results_tenant_run", "rag_evaluation_results", ["tenant_id", "run_id"]),
    ("idx_audit_logs_tenant_created", "audit_logs", ["tenant_id", "created_at"]),
    ("idx_llm_calls_tenant_user_created", "llm_calls", ["tenant_id", "user_id", "created_at"]),
]

SINGLE_USER_ROLE_CHECK = "role IN ('admin', 'user', 'viewer')"
MULTI_TENANT_ROLE_CHECK = "role IN ('platform_admin', 'tenant_admin', 'user', 'viewer')"


def upgrade() -> None:
    for idx_name, table_name, _cols in TENANT_INDEXES:
        op.drop_index(idx_name, table_name=table_name, if_exists=True)

    for table_name in ALL_TENANT_TABLES:
        op.drop_column(table_name, "tenant_id")

    op.drop_table("tenants")

    op.drop_constraint(op.f("ck_users_role_valid"), "users", type_="check")
    op.execute(
        sa.text("UPDATE users SET role = 'admin' WHERE role IN ('platform_admin', 'tenant_admin')")
    )
    op.create_check_constraint("role_valid", "users", SINGLE_USER_ROLE_CHECK)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_role_valid"), "users", type_="check")
    op.execute(sa.text("UPDATE users SET role = 'platform_admin' WHERE role = 'admin'"))
    op.create_check_constraint("role_valid", "users", MULTI_TENANT_ROLE_CHECK)

    op.create_table(
        "tenants",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("slug", sa.String(length=50), nullable=False),
        sa.Column(
            "kind",
            sa.String(length=20),
            server_default=sa.text("'customer'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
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
        sa.CheckConstraint("status IN ('active', 'suspended')", name="status_valid"),
        sa.CheckConstraint("kind IN ('customer', 'platform')", name="kind_valid"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_tenants_slug", "tenants", ["slug"], unique=True)
    op.create_index("idx_tenants_kind_status", "tenants", ["kind", "status"])
    op.create_index("idx_tenants_created_at", "tenants", ["created_at"])

    op.execute(
        sa.text(
            """
            INSERT INTO tenants (id, name, slug, kind, status)
            VALUES
                (:default_id, '默认租户', 'default', 'customer', 'active'),
                (:platform_id, '平台任务', 'platform', 'platform', 'active')
            ON CONFLICT (id) DO NOTHING
            """
        ).bindparams(default_id=DEFAULT_TENANT_ID, platform_id=PLATFORM_TENANT_ID)
    )

    for table_name in BUSINESS_TABLES:
        op.add_column(
            table_name,
            sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.execute(
            sa.text(
                f"UPDATE {table_name} SET tenant_id = :default_id WHERE tenant_id IS NULL"
            ).bindparams(default_id=DEFAULT_TENANT_ID)
        )
        op.alter_column(table_name, "tenant_id", nullable=False)
        op.create_foreign_key(
            f"fk_{table_name}_tenant_id_tenants",
            table_name,
            "tenants",
            ["tenant_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    for table_name in NULLABLE_TENANT_TABLES:
        op.add_column(
            table_name,
            sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_foreign_key(
            f"fk_{table_name}_tenant_id_tenants",
            table_name,
            "tenants",
            ["tenant_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    for idx_name, table_name, cols in TENANT_INDEXES:
        op.create_index(idx_name, table_name, cols)
