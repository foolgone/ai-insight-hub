"""API v1 路由聚合（B-212 逐步补齐各业务模块）。"""
from fastapi import APIRouter

from app.api.v1 import (
    analysis,
    api_keys,
    asr_credential,
    audit_logs,
    auth,
    copilot,
    cost,
    dashboard,
    datasource_types,
    datasources,
    demo,
    knowledge,
    llm_credential,
    observability,
    qa_datasets,
    rag,
    rag_evaluations,
    rag_targets,
    reports,
    tasks,
    users,
)

router = APIRouter()
router.include_router(auth.router, prefix="/auth", tags=["认证"])
router.include_router(api_keys.router, prefix="/api-keys", tags=["API 密钥"])
router.include_router(users.router, prefix="/users", tags=["用户"])
router.include_router(llm_credential.router, prefix="/users", tags=["用户"])
router.include_router(asr_credential.router, prefix="/users", tags=["用户"])
router.include_router(datasource_types.router, prefix="/datasource-types", tags=["数据源"])
router.include_router(datasources.router, prefix="/datasources", tags=["数据源"])
router.include_router(analysis.router, prefix="/datasources", tags=["分析"])
router.include_router(knowledge.router, prefix="/datasources", tags=["知识库"])
router.include_router(reports.datasource_router, prefix="/datasources", tags=["报告"])
router.include_router(reports.router, prefix="/reports", tags=["报告"])
router.include_router(qa_datasets.router, prefix="/qa-datasets", tags=["RAG 评测"])
router.include_router(rag.router, prefix="/rag", tags=["RAG 评测"])
router.include_router(rag_targets.router, prefix="/rag/targets", tags=["RAG 评测"])
router.include_router(rag_evaluations.router, prefix="/rag/evaluations", tags=["RAG 评测"])
router.include_router(observability.router, prefix="/observability", tags=["可观测与链路"])
router.include_router(copilot.router, prefix="/copilot", tags=["AI 助手"])
router.include_router(tasks.router, prefix="/tasks", tags=["任务"])
router.include_router(dashboard.router, prefix="/dashboard", tags=["仪表盘"])
router.include_router(cost.router, prefix="/cost", tags=["成本"])
router.include_router(audit_logs.router, prefix="/audit-logs", tags=["审计"])
router.include_router(demo.router, prefix="/demo", tags=["演示"])

__all__ = ["router"]
