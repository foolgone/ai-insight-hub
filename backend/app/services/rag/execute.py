"""执行一次 RAG 查询并落库（Phase 2）。

职责：
1. 调适配器（``retrieve`` / ``query``），失败也落 trace（status=failed + 错误原文）；
2. 把结果写成 ``rag_traces``（含上下文、配置快照、缺失字段、原始响应）。

不做：指标计算、judge 调用（Phase 3）。
"""
from __future__ import annotations

import time
import uuid
from collections.abc import Mapping
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import ErrorCode
from app.core.exceptions import (
    AIInsightHubException,
    QaDatasetNotFoundError,
    RagTraceNotFoundError,
)
from app.core.ownership import assert_owner
from app.core.pagination import PaginationParams
from app.core.tracing import (
    SpanData,
    current_trace_context,
    get_default_span_recorder,
    new_span_id,
    now_utc_naive,
    prepare_payload,
    redact_sensitive,
    trace_scope,
)
from app.models import QaDatasetItem, RagTrace, User
from app.ports.rag import RAGMode, RAGPort, RAGResult, RetrievedContext
from app.repositories import qa_dataset as qa_repo
from app.repositories import rag_trace as trace_repo
from app.schemas.base import Pagination


def _context_payload(context: RetrievedContext) -> dict[str, Any]:
    return {
        "document_id": context.document_id,
        "chunk_id": context.chunk_id,
        "title": context.title,
        "content": context.content,
        "score": context.score,
        "rank": context.rank,
        "metadata": dict(context.metadata or {}),
    }


async def load_item_for_user(
    session: AsyncSession, *, user: User, dataset_item_id: uuid.UUID
) -> QaDatasetItem:
    """校验条目归属（item → version → dataset → user）。"""
    item = await qa_repo.get_item(session, dataset_item_id)
    if item is None:
        raise QaDatasetNotFoundError(details={"item_id": str(dataset_item_id)})
    version = await qa_repo.get_version(session, item.version_id)
    if version is None:
        raise QaDatasetNotFoundError(details={"version_id": str(item.version_id)})
    dataset = await qa_repo.get_dataset(session, version.dataset_id)
    if dataset is None:
        raise QaDatasetNotFoundError(details={"dataset_id": str(version.dataset_id)})
    assert_owner(dataset.user_id, user)
    return item


def assert_weknora_config_allowed(
    user: User,
    adapter_name: str,
    config: Mapping[str, Any] | None,
) -> None:
    """防跨租户 IDOR：非管理员禁止覆盖共享 WeKnora 的 KB/Agent/Tenant 标识。"""
    if adapter_name.strip().lower() != "weknora" or user.role == "admin" or not config:
        return
    restricted = {
        "knowledge_base_id": settings.WEKNORA_KB_ID,
        "agent_id": settings.WEKNORA_AGENT_ID,
        "tenant_id": settings.WEKNORA_TENANT_ID,
    }
    for key, allowed_default in restricted.items():
        if key in config and str(config[key] or "") != str(allowed_default or ""):
            raise AIInsightHubException(
                "非管理员不可覆盖外部 WeKnora 知识库或 Agent 标识",
                code=ErrorCode.AUTH_FORBIDDEN,
                status_code=403,
                details={"field": key, "adapter": "weknora"},
            )


async def list_traces(
    session: AsyncSession,
    *,
    user: User,
    task_id: uuid.UUID | None = None,
    dataset_item_id: uuid.UUID | None = None,
    status: str | None = None,
    adapter: str | None = None,
    params: PaginationParams,
) -> tuple[list[RagTrace], Pagination]:
    scope = None if user.role == "admin" else user.id
    return await trace_repo.list_traces(
        session,
        user_id=scope,
        task_id=task_id,
        dataset_item_id=dataset_item_id,
        status=status,
        adapter=adapter,
        params=params,
    )


async def get_trace(session: AsyncSession, *, user: User, trace_id: uuid.UUID) -> RagTrace:
    trace = await trace_repo.get_trace(session, trace_id)
    if trace is None:
        raise RagTraceNotFoundError(details={"trace_id": str(trace_id)})
    assert_owner(trace.user_id, user)
    return trace


async def execute_query(
    session: AsyncSession,
    *,
    user: User,
    adapter: RAGPort,
    query: str,
    mode: RAGMode,
    dataset_item_id: uuid.UUID | None = None,
    config: Mapping[str, Any] | None = None,
    task_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
) -> RagTrace:
    """执行一次查询并返回 trace；同一幂等键重复调用返回既有 trace。"""
    assert_weknora_config_allowed(user, adapter.name, config)
    if dataset_item_id is not None:
        await load_item_for_user(session, user=user, dataset_item_id=dataset_item_id)

    if idempotency_key:
        existing = await trace_repo.get_by_idempotency_key(session, idempotency_key)
        if existing is not None:
            logger.info("rag trace idempotent hit key={} trace={}", idempotency_key, existing.id)
            return existing

    bind_context = getattr(adapter, "bind_context", None)
    if callable(bind_context):
        bind_context(session=session, user=user)

    rag_trace_id = uuid.uuid4()
    parent_ctx = current_trace_context()
    # 在线单次查询直接复用 rag_traces.id 作为 agent_spans.trace_id；批量任务共享根 trace_id
    span_trace_id = parent_ctx.trace_id if parent_ctx is not None else rag_trace_id
    span_parent_id = parent_ctx.parent_span_id if parent_ctx is not None else None
    span_id = new_span_id()
    span_started_at = now_utc_naive()

    started = time.perf_counter()
    result: RAGResult | None = None
    error: str | None = None
    with trace_scope(
        trace_id=span_trace_id,
        span_id=span_id,
        task_id=task_id,
        rag_trace_id=rag_trace_id,
        user_id=user.id,
    ):
        try:
            if mode == "retrieve":
                result = await adapter.retrieve(query, config=config)
            else:
                result = await adapter.query(query, config=config)
        except Exception as exc:  # noqa: BLE001 - 外部失败必须落 trace，不能吞
            error = f"{type(exc).__name__}: {exc}"[:2000]
            logger.warning(
                "rag adapter failed adapter={} mode={} error={}", adapter.name, mode, error
            )

    elapsed_ms = int((time.perf_counter() - started) * 1000)

    if result is not None:
        trace = RagTrace(
            id=rag_trace_id,
            user_id=user.id,
            dataset_item_id=dataset_item_id,
            task_id=task_id,
            idempotency_key=idempotency_key,
            adapter=adapter.name,
            mode=result.mode,
            context_source=result.context_source,
            external_session_id=result.external_session_id,
            query=result.query,
            answer=result.answer,
            retrieved_contexts=[_context_payload(item) for item in result.contexts],
            raw_response=result.raw,
            model_config=dict(result.model_config or {}),
            retrieval_config=dict(result.retrieval_config or {}),
            prompt_snapshot=dict(result.prompt_snapshot or {}),
            latency_ms=result.latency_ms,
            token_usage=dict(result.token_usage) if result.token_usage else None,
            missing=list(result.missing),
            status="success",
            error_message=None,
        )
    else:
        trace = RagTrace(
            id=rag_trace_id,
            user_id=user.id,
            dataset_item_id=dataset_item_id,
            task_id=task_id,
            idempotency_key=idempotency_key,
            adapter=adapter.name,
            mode=mode,
            context_source="none",
            query=query,
            answer=None,
            retrieved_contexts=[],
            raw_response=None,
            model_config={},
            retrieval_config=dict(config or {}),
            prompt_snapshot={},
            latency_ms=elapsed_ms,
            token_usage=None,
            missing=["retrieved_contexts", "token_usage"],
            status="failed",
            error_message=error,
        )

    # 请求配置指纹：Trace 复用的唯一比较基准（含 KB / Agent / Tenant / top_k）。
    # 适配器回显（match_count 等）与请求配置形状不同，不能直接比较。
    trace.retrieval_config = {
        **dict(trace.retrieval_config or {}),
        "_request_config": dict(config or {}),
    }

    await trace_repo.add_trace(session, trace)
    recorder = get_default_span_recorder()
    if recorder is not None:
        req_cfg = dict(config or {})
        in_payload, in_trunc = prepare_payload(
            {"query": query, "mode": mode, "config": req_cfg}, capture=True
        )
        out_payload, out_trunc = prepare_payload(
            {
                "answer": trace.answer,
                "contexts": [
                    {
                        "document_id": c.get("document_id"),
                        "chunk_id": c.get("chunk_id"),
                        "score": c.get("score"),
                        "content": c.get("content"),
                    }
                    for c in (trace.retrieved_contexts or [])[:8]
                ],
            },
            capture=True,
        )
        span = SpanData(
            trace_id=span_trace_id,
            span_id=span_id,
            parent_span_id=span_parent_id,
            task_id=task_id,
            rag_trace_id=rag_trace_id,
            user_id=user.id,
            span_kind="retrieval" if mode == "retrieve" else "tool",
            name=f"rag.{mode}",
            agent_name=f"rag_{mode}",
            status="ok" if trace.status == "success" else "error",
            started_at=span_started_at,
            ended_at=now_utc_naive(),
            duration_ms=max(int(trace.latency_ms or elapsed_ms), 0),
            attributes={
                "rag.adapter": adapter.name,
                "rag.mode": mode,
                "rag.top_k": req_cfg.get("top_k"),
                "rag.retrieval_mode": req_cfg.get("retrieval_mode"),
                "rag.hybrid_alpha": req_cfg.get("hybrid_alpha"),
                "rag.score_threshold": req_cfg.get("score_threshold"),
                "rag.hit_count": len(trace.retrieved_contexts or []),
                "rag_trace_id": str(rag_trace_id),
            },
            input_payload=in_payload,
            output_payload=out_payload,
            payload_captured=True,
            payload_truncated=in_trunc or out_trunc,
            error_type="RagExecuteError" if error else None,
            error_message=redact_sensitive(error)[:2000] if error else None,
        )
        try:
            await recorder.record_span(span)
        except Exception as rec_exc:  # noqa: BLE001
            logger.warning("rag span emit failed trace={} err={}", rag_trace_id, rec_exc)
    logger.info(
        "rag trace recorded id={} adapter={} mode={} status={} contexts={} latency_ms={}",
        trace.id,
        trace.adapter,
        trace.mode,
        trace.status,
        len(trace.retrieved_contexts or []),
        trace.latency_ms,
    )
    return trace


def context_available(trace: RagTrace) -> bool:
    """本次执行是否真的拿到了上下文（用于前端/指标显式判断，不靠长度猜）。"""
    return bool(trace.retrieved_contexts)


__all__ = [
    "assert_weknora_config_allowed",
    "context_available",
    "execute_query",
    "get_trace",
    "list_traces",
    "load_item_for_user",
]
