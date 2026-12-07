"""可观测与链路追踪查询/清理服务（Phase 3A）。"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from typing import Any, Literal

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import (
    QaDatasetImmutableError,
    QaDatasetImportInvalidError,
    QaDatasetNotFoundError,
    RagTraceNotFoundError,
)
from app.core.ownership import assert_owner
from app.core.pagination import PaginationParams
from app.core.tracing import now_utc_naive
from app.models import QaDatasetItem, RagTrace, Report, Task, User
from app.repositories import agent_spans as repo
from app.repositories import qa_dataset as qa_repo
from app.repositories import rag_trace as rag_trace_repo
from app.schemas.base import Pagination
from app.schemas.observability import (
    AgentSpanRead,
    AgentStatsBucket,
    LatencyScope,
    ObservabilityOverviewRead,
    PromoteEvidenceInput,
    PromoteTraceDatasetItemRequest,
    PromoteTraceDatasetItemResponse,
    TimeSeriesPoint,
    TraceDetailRead,
    TraceListItem,
)
from app.services import qa_dataset_service


def _span_to_read(span: Any) -> AgentSpanRead:
    return AgentSpanRead(
        id=span.id,
        trace_id=span.trace_id,
        span_id=span.span_id,
        parent_span_id=span.parent_span_id,
        task_id=span.task_id,
        rag_trace_id=span.rag_trace_id,
        user_id=span.user_id,
        datasource_id=span.datasource_id,
        span_kind=span.span_kind,
        name=span.name,
        agent_name=span.agent_name,
        model=span.model,
        status=span.status,
        started_at=span.started_at,
        ended_at=span.ended_at,
        duration_ms=int(span.duration_ms or 0),
        input_tokens=int(span.input_tokens or 0),
        output_tokens=int(span.output_tokens or 0),
        cost_usd=float(span.cost_usd or 0),
        attributes=dict(span.attributes or {}),
        input_payload=span.input_payload,
        output_payload=span.output_payload,
        payload_captured=bool(span.payload_captured),
        payload_truncated=bool(span.payload_truncated),
        error_type=span.error_type,
        error_message=span.error_message,
    )


async def get_overview(
    session: AsyncSession,
    *,
    user: User,
    hours: int = 24,
    agent_name: str | None = None,
    latency_scope: LatencyScope = "agent",
    filter_user_id: uuid.UUID | None = None,
) -> ObservabilityOverviewRead:
    """获取时间窗内聚合可观测概览；非 admin 严格按当前用户隔离。"""
    effective_user_id = filter_user_id if user.role == "admin" else user.id
    clamped_hours = max(1, min(int(hours), 24 * 90))
    start_at = now_utc_naive() - timedelta(hours=clamped_hours)
    bucket_unit: Literal["day", "hour"] = "day" if clamped_hours > 48 else "hour"
    raw = await repo.get_overview_stats(
        session,
        user_id=effective_user_id,
        start_at=start_at,
        agent_name=agent_name,
        latency_scope=latency_scope,
        bucket_unit=bucket_unit,
    )
    return ObservabilityOverviewRead(
        hours=clamped_hours,
        latency_scope=latency_scope,
        total_spans=raw["total_spans"],
        trace_count=raw["trace_count"],
        scoped_calls=raw["scoped_calls"],
        scoped_errors=raw["scoped_errors"],
        success_rate=raw["success_rate"],
        p50_duration_ms=raw["p50_duration_ms"],
        p95_duration_ms=raw["p95_duration_ms"],
        avg_duration_ms=raw["avg_duration_ms"],
        input_tokens=raw["input_tokens"],
        output_tokens=raw["output_tokens"],
        cost_usd=raw["cost_usd"],
        by_agent=[AgentStatsBucket(**item) for item in raw["by_agent"]],
        series=[TimeSeriesPoint(**item) for item in raw["series"]],
    )


async def list_traces(
    session: AsyncSession,
    *,
    user: User,
    agent_name: str | None = None,
    status: str | None = None,
    task_id: uuid.UUID | None = None,
    rag_trace_id: uuid.UUID | None = None,
    min_duration_ms: int | None = None,
    q: str | None = None,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    filter_user_id: uuid.UUID | None = None,
    params: PaginationParams,
) -> tuple[list[TraceListItem], Pagination]:
    """两阶段分页检索链路列表；非 admin 仅可见本人链路。"""
    effective_user_id = filter_user_id if user.role == "admin" else user.id
    rows, page_meta = await repo.list_traces_two_stage(
        session,
        user_id=effective_user_id,
        agent_name=agent_name,
        status=status,
        task_id=task_id,
        rag_trace_id=rag_trace_id,
        min_duration_ms=min_duration_ms,
        q=q,
        start_at=start_at,
        end_at=end_at,
        params=params,
    )
    return [TraceListItem(**row) for row in rows], page_meta


async def get_trace_detail(
    session: AsyncSession, *, user: User, trace_id: uuid.UUID
) -> TraceDetailRead:
    """读取单条 Trace 的完整 Span 树；执行归属校验。"""
    spans = await repo.get_trace_spans(session, trace_id)
    if not spans:
        raise RagTraceNotFoundError("链路 Trace 不存在", details={"trace_id": str(trace_id)})

    owner_id = next((s.user_id for s in spans if s.parent_span_id is None and s.user_id), None)
    if owner_id is None:
        owner_id = next((s.user_id for s in spans if s.user_id is not None), None)
    if owner_id is not None:
        assert_owner(owner_id, user)
    elif user.role != "admin":
        raise RagTraceNotFoundError("链路 Trace 不存在", details={"trace_id": str(trace_id)})

    root = next((s for s in spans if s.parent_span_id is None), spans[0])
    error_count = sum(1 for s in spans if s.status == "error")
    input_tokens = sum(int(s.input_tokens or 0) for s in spans)
    output_tokens = sum(int(s.output_tokens or 0) for s in spans)
    cost_usd = sum(float(s.cost_usd or 0) for s in spans)
    return TraceDetailRead(
        trace_id=trace_id,
        root_span=_span_to_read(root),
        span_count=len(spans),
        error_count=error_count,
        total_duration_ms=int(root.duration_ms or 0),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        spans=[_span_to_read(span) for span in spans],
    )


async def cleanup_expired_spans(
    session: AsyncSession,
    *,
    retention_days: int | None = None,
    batch_size: int = 2000,
    max_batches: int = 100,
) -> int:
    """按 PG 标准子查询分批清理超过 TTL 的 ``agent_spans`` 行。"""
    days = retention_days if retention_days is not None else settings.OBSERVABILITY_RETENTION_DAYS
    cutoff = now_utc_naive() - timedelta(days=max(int(days), 1))
    total_deleted = 0
    for _ in range(max_batches):
        deleted = await repo.delete_expired_batch(session, cutoff=cutoff, batch_size=batch_size)
        await session.commit()
        total_deleted += deleted
        if deleted < batch_size:
            break
    if total_deleted:
        logger.info("cleaned expired agent_spans deleted={} cutoff={}", total_deleted, cutoff)
    return total_deleted


async def resolve_trace_owner(
    owner_kind: str, target_id: str
) -> tuple[uuid.UUID | None, uuid.UUID | None, uuid.UUID | None]:
    """根据 Celery 任务/报告 ID 查询 ``(task_id, user_id, datasource_id)``（只读短事务）。"""
    try:
        uid = uuid.UUID(target_id)
    except ValueError:
        return None, None, None
    try:
        from app.core.database import SessionLocal

        async with SessionLocal() as session:
            if owner_kind == "report":
                report = await session.get(Report, uid)
                if report is None:
                    return None, None, None
                return None, report.user_id, report.datasource_id
            task = await session.get(Task, uid)
            if task is None:
                return uid, None, None
            return task.id, task.user_id, task.datasource_id
    except Exception as exc:  # noqa: BLE001
        logger.debug("resolve_trace_owner skipped kind={} id={} err={}", owner_kind, target_id, exc)
        return (uid if owner_kind == "task" else None), None, None


def _parse_json_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def _map_promote_evidence(
    raw_items: list[PromoteEvidenceInput] | None,
    rag_trace: RagTrace | None,
) -> list[dict[str, Any]]:
    mapped: list[dict[str, Any]] = []
    if raw_items is not None:
        for entry in raw_items:
            text = (entry.evidence_text or entry.content or "").strip()
            if not text:
                continue
            mapped.append(
                {
                    "document_id": (entry.document_id or "").strip() or None,
                    "chunk_id": (entry.chunk_id or "").strip() or None,
                    "evidence_text": text[:5000],
                    "page_number": entry.page_number,
                    "metadata": dict(entry.metadata or {}),
                }
            )
        return mapped

    if rag_trace is not None:
        for ctx in (rag_trace.retrieved_contexts or [])[:10]:
            text = str(ctx.get("content") or ctx.get("evidence_text") or "").strip()
            if not text:
                continue
            mapped.append(
                {
                    "document_id": (str(ctx.get("document_id") or "").strip() or None),
                    "chunk_id": (str(ctx.get("chunk_id") or "").strip() or None),
                    "evidence_text": text[:5000],
                    "page_number": ctx.get("page_number"),
                    "metadata": dict(ctx.get("metadata") or {}),
                }
            )
    return mapped


async def promote_trace_to_dataset_item(
    session: AsyncSession,
    *,
    user: User,
    trace_id: uuid.UUID,
    payload: PromoteTraceDatasetItemRequest,
) -> PromoteTraceDatasetItemResponse:
    """将可观测 Trace（及其关联的 RagTrace）零迁移幂等回流为 QA 数据集草稿样本。"""
    spans = await repo.get_trace_spans(session, trace_id)
    if not spans:
        raise RagTraceNotFoundError("链路 Trace 不存在", details={"trace_id": str(trace_id)})

    owner_id = next((s.user_id for s in spans if s.parent_span_id is None and s.user_id), None)
    if owner_id is None:
        owner_id = next((s.user_id for s in spans if s.user_id is not None), None)
    if owner_id is not None:
        assert_owner(owner_id, user)
    elif user.role != "admin":
        raise RagTraceNotFoundError("链路 Trace 不存在", details={"trace_id": str(trace_id)})

    resolved_rag_trace_id: uuid.UUID | None = payload.rag_trace_id
    if resolved_rag_trace_id is not None:
        in_spans = any(s.rag_trace_id == resolved_rag_trace_id for s in spans)
        if not in_spans and resolved_rag_trace_id != trace_id:
            raise RagTraceNotFoundError(
                "指定的 rag_trace_id 不属于该链路 Trace",
                details={"trace_id": str(trace_id), "rag_trace_id": str(resolved_rag_trace_id)},
            )
    else:
        retrieval_span = next(
            (s for s in spans if s.span_kind == "retrieval" and s.rag_trace_id is not None),
            None,
        )
        if retrieval_span is not None:
            resolved_rag_trace_id = retrieval_span.rag_trace_id
        else:
            resolved_rag_trace_id = next(
                (s.rag_trace_id for s in spans if s.rag_trace_id is not None), None
            )

    rag_trace: RagTrace | None = None
    if resolved_rag_trace_id is not None:
        rag_trace = await rag_trace_repo.get_trace(session, resolved_rag_trace_id)
        if rag_trace is not None:
            assert_owner(rag_trace.user_id, user)
    else:
        candidate = await rag_trace_repo.get_trace(session, trace_id)
        if candidate is not None:
            assert_owner(candidate.user_id, user)
            rag_trace = candidate
            resolved_rag_trace_id = candidate.id

    target_span = next(
        (
            s
            for s in spans
            if (resolved_rag_trace_id and s.rag_trace_id == resolved_rag_trace_id)
            or s.span_kind == "retrieval"
        ),
        None,
    )
    if target_span is None:
        target_span = next((s for s in spans if s.parent_span_id is None), spans[0])

    input_dict = _parse_json_dict(target_span.input_payload)
    output_dict = _parse_json_dict(target_span.output_payload)

    query_text = (payload.query or "").strip()
    if not query_text and rag_trace is not None:
        query_text = (rag_trace.query or "").strip()
    if not query_text:
        query_text = str(input_dict.get("query") or "").strip()
    if not query_text:
        raise QaDatasetImportInvalidError(
            "无法从 Trace 提取有效问题，请手动填写 query",
            details={"trace_id": str(trace_id)},
        )

    gold_answer = payload.gold_answer
    if gold_answer is None and rag_trace is not None:
        gold_answer = rag_trace.answer
    if gold_answer is None and output_dict.get("answer") is not None:
        gold_answer = str(output_dict["answer"])
    if gold_answer is not None:
        gold_answer = gold_answer.strip()[:20000] or None

    gold_evidence = _map_promote_evidence(payload.gold_evidence, rag_trace)

    dataset = await qa_repo.get_dataset(session, payload.dataset_id)
    if dataset is None:
        raise QaDatasetNotFoundError(details={"dataset_id": str(payload.dataset_id)})
    assert_owner(dataset.user_id, user)

    created_draft_version = False
    if payload.version_id is not None:
        version = await qa_repo.get_version(session, payload.version_id)
        if version is None or version.dataset_id != dataset.id:
            raise QaDatasetNotFoundError(
                details={"dataset_id": str(dataset.id), "version_id": str(payload.version_id)}
            )
        if version.status != qa_dataset_service.DRAFT:
            raise QaDatasetImmutableError(
                "仅支持回流到草稿（draft）版本，已发布版本快照不可直接修改",
                details={"version_id": str(version.id), "status": version.status},
            )
    else:
        versions = await qa_repo.list_versions(session, dataset.id)
        draft_version = next((v for v in versions if v.status == qa_dataset_service.DRAFT), None)
        if draft_version is not None:
            version = draft_version
        elif payload.auto_create_draft:
            latest_published = next(
                (v for v in versions if v.status == qa_dataset_service.PUBLISHED), None
            )
            version = await qa_dataset_service.create_version(
                session,
                user=user,
                dataset_id=dataset.id,
                note="从可观测 Trace 回流自动创建草稿",
                from_version_id=latest_published.id if latest_published else None,
            )
            created_draft_version = True
        else:
            raise QaDatasetImmutableError(
                "目标数据集当前没有草稿版本，请先创建草稿或允许自动新建草稿",
                details={"dataset_id": str(dataset.id)},
            )

    key_suffix = payload.rag_trace_id or trace_id
    item_key = f"TRACE-{key_suffix}"[:80]
    new_item = QaDatasetItem(
        version_id=version.id,
        item_key=item_key,
        query=query_text[:10000],
        gold_answer=gold_answer,
        gold_evidence=gold_evidence,
        category=payload.category,
        difficulty=None,
        source="observability_trace",
        split=payload.split,
        item_metadata={
            "source_trace_id": str(trace_id),
            "source_rag_trace_id": str(resolved_rag_trace_id) if resolved_rag_trace_id else None,
        },
    )
    inserted = await qa_repo.insert_item_ignore_conflict(session, new_item)
    stored = await qa_repo.get_item_by_key(session, version.id, item_key)
    assert stored is not None
    if inserted:
        version.item_count = await qa_repo.count_items(session, version.id)
        await session.flush()

    return PromoteTraceDatasetItemResponse(
        dataset_id=dataset.id,
        version_id=version.id,
        version=version.version,
        item_id=stored.id,
        item_key=stored.item_key,
        created=inserted,
        created_draft_version=created_draft_version,
        item_count=version.item_count,
    )


__all__ = [
    "cleanup_expired_spans",
    "get_overview",
    "get_trace_detail",
    "list_traces",
    "promote_trace_to_dataset_item",
    "resolve_trace_owner",
]
