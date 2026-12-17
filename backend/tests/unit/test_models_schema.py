"""B-204 ORM 模型契约测试（与数据库设计 §3 对齐）。"""
from __future__ import annotations

import pytest

from app.models import Base, CleanedData, KnowledgeBase, LlmCall, PromptVersion, User

pytestmark = pytest.mark.unit

EXPECTED_TABLES = {
    "users",
    "user_identities",
    "data_sources",
    "datasource_types",
    "raw_data",
    "cleaned_data",
    "analysis_results",
    "knowledge_base",
    "knowledge_gaps",
    "reports",
    "tasks",
    "api_keys",
    "audit_logs",
    "audit_outbox",
    "webhooks",
    "prompt_versions",
    "prompt_usage_logs",
    "version_rollback_logs",
    "llm_calls",
    "user_llm_credentials",
    # RAG 评测数据集（迁移 019，Phase 1）
    "qa_datasets",
    "qa_dataset_versions",
    "qa_dataset_items",
    # RAG Trace（迁移 020，Phase 2）
    "rag_traces",
    # RAG 批量评测（迁移 021，Phase 3C）
    "rag_evaluation_runs",
    "rag_evaluation_results",
    # RAG Case 人工复核与归因（迁移 031，Phase 2）
    "rag_case_reviews",
    # Agent 全链路可观测 Span（迁移 032，Phase 3A）
    "agent_spans",
    # 第三方 RAG 被测目标（迁移 033，Phase 4 1A）
    "rag_targets",
    # 平台可配置交互式 Copilot（迁移 034，Phase 5A）
    "copilot_configs",
    "copilot_sessions",
    "copilot_messages",
}


def _table(name: str):
    return Base.metadata.tables[name]


def test_all_tables_registered() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES
    assert len(Base.metadata.tables) == 32


@pytest.mark.parametrize(
    ("table", "columns"),
    [
        (
            "users",
            {
                "id",
                "email",
                "password_hash",
                "phone",
                "email_verified_at",
                "password_updated_at",
                "profile_meta",
                "role",
                "quota",
                "usage",
                "deleted_at",
            },
        ),
        (
            "user_identities",
            {
                "id",
                "user_id",
                "provider",
                "provider_user_id",
                "provider_username",
                "provider_email",
                "provider_email_verified",
                "avatar_url",
                "raw_profile",
            },
        ),
        ("data_sources", {"id", "user_id", "type", "status", "workflow_status", "config"}),
        (
            "datasource_types",
            {"id", "owner_user_id", "code", "label", "sort_order", "is_system", "is_active"},
        ),
        ("raw_data", {"id", "datasource_id", "raw_content", "file_info", "status"}),
        ("cleaned_data", {"id", "datasource_id", "raw_data_id", "embedding", "issues"}),
        ("analysis_results", {"id", "datasource_id", "data_id", "analysis_type", "result"}),
        ("knowledge_base", {"id", "question", "answer", "source", "is_seed", "embedding"}),
        ("reports", {"id", "datasource_id", "user_id", "report_type", "format", "status"}),
        ("tasks", {"id", "task_type", "status", "progress", "celery_task_id"}),
        ("api_keys", {"id", "user_id", "key_hash", "key_prefix", "scopes"}),
        ("audit_logs", {"id", "user_id", "action", "resource_type", "ip_address"}),
        ("webhooks", {"id", "user_id", "url", "events", "secret"}),
        ("prompt_versions", {"id", "agent_name", "version", "system_prompt", "is_default"}),
        ("prompt_usage_logs", {"id", "prompt_version_id", "agent_name", "version", "cost"}),
        ("version_rollback_logs", {"id", "agent_name", "from_version", "to_version"}),
        ("llm_calls", {"id", "idempotency_key", "model", "total_cost", "status"}),
        # RAG 评测数据集（迁移 019）
        ("qa_datasets", {"id", "user_id", "name", "source_type", "created_at"}),
        (
            "qa_dataset_versions",
            {"id", "dataset_id", "version", "status", "item_count", "checksum"},
        ),
        (
            "qa_dataset_items",
            {
                "id",
                "version_id",
                "item_key",
                "query",
                "gold_answer",
                "gold_evidence",
                "split",
                "metadata",
            },
        ),
        (
            "rag_traces",
            {
                "id",
                "user_id",
                "dataset_item_id",
                "adapter",
                "mode",
                "context_source",
                "retrieved_contexts",
                "status",
                "missing",
            },
        ),
        # RAG 批量评测（迁移 021）
        (
            "rag_evaluation_runs",
            {
                "id",
                "user_id",
                "task_id",
                "parent_run_id",
                "attempt",
                "retry_scope",
                "dataset_version_id",
                "dataset_checksum",
                "execution_mode",
                "adapter",
                "retrieval_config",
                "judge_config",
                "config_snapshot",
                "item_selection",
                "total_items",
                "completed_items",
                "skipped_items",
                "failed_items",
                "status",
                "aggregate",
                "last_heartbeat_at",
            },
        ),
        (
            "rag_evaluation_results",
            {
                "id",
                "run_id",
                "dataset_item_id",
                "trace_id",
                "metric_name",
                "metric_version",
                "status",
                "score",
                "skipped_reason",
                "details",
                "judge_config",
                "raw_output",
                "raw_truncated",
                "latency_ms",
                "error_message",
            },
        ),
    ],
)
def test_required_columns_exist(table: str, columns: set[str]) -> None:
    assert columns <= set(_table(table).columns.keys())


def test_foreign_keys_follow_design() -> None:
    def fk_targets(name: str) -> set[tuple[str, str]]:
        table = _table(name)
        return {(fk.parent.name, fk.column.table.name) for fk in table.foreign_keys}

    assert ("user_id", "users") in fk_targets("data_sources")
    assert ("datasource_id", "data_sources") in fk_targets("cleaned_data")
    assert ("datasource_id", "data_sources") in fk_targets("analysis_results")
    assert ("datasource_id", "data_sources") in fk_targets("reports")
    assert ("prompt_version_id", "prompt_versions") in fk_targets("prompt_usage_logs")
    assert ("user_id", "users") in fk_targets("llm_calls")

    # T10：cleaned_data.raw_data_id 为数据库外键（raw_data，ON DELETE CASCADE）
    assert ("raw_data_id", "raw_data") in fk_targets("cleaned_data")
    # analysis_results.data_id 仍为逻辑外键：不建 REFERENCES
    assert "data_id" not in {fk.parent.name for fk in _table("analysis_results").foreign_keys}


def test_cleaned_data_fk_cascades_on_delete() -> None:
    fk = next(fk for fk in _table("cleaned_data").foreign_keys if fk.parent.name == "raw_data_id")
    assert fk.ondelete == "CASCADE"


def test_audit_log_user_fk_sets_null() -> None:
    fk = next(item for item in _table("audit_logs").foreign_keys if item.parent.name == "user_id")
    assert fk.ondelete == "SET NULL"


def test_embedding_columns_are_384_dim() -> None:
    assert CleanedData.__table__.c.embedding.type.dim == 384
    assert KnowledgeBase.__table__.c.embedding.type.dim == 384


def test_hnsw_indexes_match_design() -> None:
    for table, index_name in (
        (CleanedData, "idx_cleaned_data_embedding"),
        (KnowledgeBase, "idx_kb_embedding"),
    ):
        index = next(i for i in table.__table__.indexes if i.name == index_name)
        options = index.dialect_options["postgresql"]
        assert options["using"] == "hnsw"
        assert options["with"] == {"m": 16, "ef_construction": 64}


def test_partial_and_gin_indexes_exist() -> None:
    tables = Base.metadata.tables

    users_where = next(
        i for i in tables["users"].indexes if i.name == "idx_users_email"
    ).dialect_options["postgresql"]["where"]
    assert users_where is not None

    assert any(i.name == "idx_cleaned_data_ds_quality" for i in tables["cleaned_data"].indexes)
    assert any(
        i.dialect_options["postgresql"].get("using") == "gin"
        for i in tables["data_sources"].indexes
    )


def test_unique_constraints() -> None:
    user_unique_indexes = {idx.name for idx in User.__table__.indexes if idx.unique}
    assert {"uq_users_email_active", "uq_users_phone_active"} <= user_unique_indexes
    assert LlmCall.__table__.c.idempotency_key is not None
    unique_indexes = {i.name for i in LlmCall.__table__.indexes if i.unique}
    assert "uk_llm_calls_idempotency" in unique_indexes

    prompt_version_uniques = {
        tuple(c.name for c in constraint.columns)
        for constraint in PromptVersion.__table__.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    assert ("agent_name", "version") in prompt_version_uniques


def test_enum_check_constraints() -> None:
    checks = {
        constraint.name
        for constraint in _table("tasks").constraints
        if constraint.__class__.__name__ == "CheckConstraint"
    }
    assert {
        "ck_tasks_status_valid",
        "ck_tasks_task_type_valid",
        "ck_tasks_progress_range",
    } <= checks
