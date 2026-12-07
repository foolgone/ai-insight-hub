"""AgentSpan 数据访问仓储（Phase 3A）。

- 写入使用 PG ``ON CONFLICT (trace_id, span_id) DO NOTHING`` 保证幂等；
- Trace 列表使用两阶段分页（先分页取 Root Span，再仅对当前页 ``trace_id`` 做子 Span 聚合）；
- TTL 清理使用 PostgreSQL 标准子查询分批删除（禁止 MySQL ``DELETE ... LIMIT``）。
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import Select, case, delete, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.pagination import PaginationParams
from app.core.tracing import SpanData, now_utc_naive
from app.models.agent_span import AgentSpan
from app.repositories.pagination import paginate
from app.schemas.base import Pagination


def _span_row_values(span: SpanData) -> dict[str, Any]:
    return {
        "id": uuid.uuid4(),
        "trace_id": span.trace_id,
        "span_id": span.span_id[:32],
        "parent_span_id": span.parent_span_id[:32] if span.parent_span_id else None,
        "task_id": span.task_id,
        "rag_trace_id": span.rag_trace_id,
        "user_id": span.user_id,
        "datasource_id": span.datasource_id,
        "span_kind": span.span_kind,
        "name": span.name[:160],
        "agent_name": span.agent_name[:64] if span.agent_name else None,
        "model": span.model[:100] if span.model else None,
        "status": span.status,
        "started_at": span.started_at,
        "ended_at": span.ended_at,
        "duration_ms": max(int(span.duration_ms), 0),
        "input_tokens": max(int(span.input_tokens), 0),
        "output_tokens": max(int(span.output_tokens), 0),
        "cost_usd": span.cost_usd
        if isinstance(span.cost_usd, Decimal)
        else Decimal(str(span.cost_usd)),
        "attributes": dict(span.attributes or {}),
        "input_payload": span.input_payload,
        "output_payload": span.output_payload,
        "payload_captured": bool(span.payload_captured),
        "payload_truncated": bool(span.payload_truncated),
        "error_type": span.error_type[:120] if span.error_type else None,
        "error_message": span.error_message[:2000] if span.error_message else None,
        "created_at": span.ended_at or now_utc_naive(),
    }


async def insert_spans_ignore_conflicts(session: AsyncSession, spans: Sequence[SpanData]) -> int:
    """幂等批量写入 Span；同一 ``(trace_id, span_id)`` 冲突自动跳过。"""
    if not spans:
        return 0
    stmt = (
        pg_insert(AgentSpan.__table__)  # type: ignore[arg-type]
        .values([_span_row_values(span) for span in spans])
        .on_conflict_do_nothing(index_elements=["trace_id", "span_id"])
    )
    result = await session.execute(stmt)
    return int(result.rowcount or 0)


async def delete_expired_batch(
    session: AsyncSession, *, cutoff: datetime, batch_size: int = 2000
) -> int:
    """按 PostgreSQL 标准子查询分批清理过期 Span，避免长事务锁表。"""
    subq = (
        select(AgentSpan.id)
        .where(AgentSpan.created_at < cutoff)
        .order_by(AgentSpan.created_at.asc())
        .limit(max(int(batch_size), 1))
    )
    stmt = delete(AgentSpan).where(AgentSpan.id.in_(subq))
    result = await session.execute(stmt)
    return int(result.rowcount or 0)


async def get_trace_spans(session: AsyncSession, trace_id: uuid.UUID) -> list[AgentSpan]:
    """读取单条 Trace 下的全部 Span，按开始时间升序返回。"""
    rows = await session.execute(
        select(AgentSpan)
        .where(AgentSpan.trace_id == trace_id)
        .order_by(AgentSpan.started_at.asc(), AgentSpan.id.asc())
    )
    return list(rows.scalars().all())


def _parse_uuid_or_none(raw: str | None) -> uuid.UUID | None:
    if not raw:
        return None
    try:
        return uuid.UUID(raw.strip())
    except ValueError:
        return None


async def list_traces_two_stage(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    agent_name: str | None,
    status: str | None,
    task_id: uuid.UUID | None,
    rag_trace_id: uuid.UUID | None,
    min_duration_ms: int | None,
    q: str | None,
    start_at: datetime | None,
    end_at: datetime | None,
    params: PaginationParams,
) -> tuple[list[dict[str, Any]], Pagination]:
    """两阶段分页检索 Trace 列表：
    1. 仅针对 Root Span（``parent_span_id IS NULL``）做过滤与分页，取出本页 ``trace_id``；
    2. 仅针对当前页最多 ``limit`` 个 ``trace_id`` 聚合子 Span 数量、错误数、Token 与成本。
    """
    root_stmt: Select = select(AgentSpan).where(AgentSpan.parent_span_id.is_(None))
    if user_id is not None:
        root_stmt = root_stmt.where(AgentSpan.user_id == user_id)
    if task_id is not None:
        root_stmt = root_stmt.where(AgentSpan.task_id == task_id)
    if min_duration_ms is not None:
        root_stmt = root_stmt.where(AgentSpan.duration_ms >= min_duration_ms)
    if start_at is not None:
        root_stmt = root_stmt.where(AgentSpan.started_at >= start_at)
    if end_at is not None:
        root_stmt = root_stmt.where(AgentSpan.started_at <= end_at)

    child = aliased(AgentSpan)
    if rag_trace_id is not None:
        root_stmt = root_stmt.where(
            or_(
                AgentSpan.rag_trace_id == rag_trace_id,
                exists(
                    select(1).where(
                        child.trace_id == AgentSpan.trace_id,
                        child.rag_trace_id == rag_trace_id,
                    )
                ),
            )
        )
    if agent_name:
        root_stmt = root_stmt.where(
            or_(
                AgentSpan.agent_name == agent_name,
                exists(
                    select(1).where(
                        child.trace_id == AgentSpan.trace_id,
                        child.agent_name == agent_name,
                    )
                ),
            )
        )
    if status == "error":
        root_stmt = root_stmt.where(
            or_(
                AgentSpan.status == "error",
                exists(
                    select(1).where(
                        child.trace_id == AgentSpan.trace_id,
                        child.status == "error",
                    )
                ),
            )
        )
    elif status in ("ok", "cancelled"):
        root_stmt = root_stmt.where(AgentSpan.status == status)

    if q and q.strip():
        needle = q.strip()
        parsed = _parse_uuid_or_none(needle)
        like_pat = f"%{needle}%"
        if parsed is not None:
            root_stmt = root_stmt.where(
                or_(
                    AgentSpan.trace_id == parsed,
                    AgentSpan.task_id == parsed,
                    AgentSpan.rag_trace_id == parsed,
                )
            )
        else:
            root_stmt = root_stmt.where(
                or_(
                    AgentSpan.name.ilike(like_pat),
                    AgentSpan.agent_name.ilike(like_pat),
                )
            )

    root_stmt = root_stmt.order_by(AgentSpan.started_at.desc(), AgentSpan.id.desc())
    roots, page_meta = await paginate(session, root_stmt, params)
    if not roots:
        return [], page_meta

    trace_ids = [row.trace_id for row in roots]
    agg_rows = await session.execute(
        select(
            AgentSpan.trace_id,
            func.count(AgentSpan.id).label("span_count"),
            func.sum(case((AgentSpan.status == "error", 1), else_=0)).label("error_count"),
            func.coalesce(func.sum(AgentSpan.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(AgentSpan.output_tokens), 0).label("output_tokens"),
            func.coalesce(func.sum(AgentSpan.cost_usd), 0).label("cost_usd"),
            func.max(AgentSpan.duration_ms).label("max_span_duration_ms"),
            func.count(AgentSpan.rag_trace_id).label("rag_span_count"),
        )
        .where(AgentSpan.trace_id.in_(trace_ids))
        .group_by(AgentSpan.trace_id)
    )
    agg_map = {row.trace_id: row for row in agg_rows.all()}

    items: list[dict[str, Any]] = []
    for root in roots:
        agg = agg_map.get(root.trace_id)
        items.append(
            {
                "trace_id": root.trace_id,
                "root_span_id": root.span_id,
                "name": root.name,
                "span_kind": root.span_kind,
                "agent_name": root.agent_name,
                "model": root.model,
                "status": (
                    "error"
                    if (root.status == "error" or (agg and int(agg.error_count or 0) > 0))
                    else root.status
                ),
                "task_id": root.task_id,
                "rag_trace_id": root.rag_trace_id,
                "has_rag": bool(root.rag_trace_id or (agg and int(agg.rag_span_count or 0) > 0)),
                "user_id": root.user_id,
                "started_at": root.started_at,
                "ended_at": root.ended_at,
                "duration_ms": root.duration_ms,
                "span_count": int(agg.span_count) if agg else 1,
                "error_count": int(agg.error_count or 0)
                if agg
                else (1 if root.status == "error" else 0),
                "input_tokens": int(agg.input_tokens or 0) if agg else root.input_tokens,
                "output_tokens": int(agg.output_tokens or 0) if agg else root.output_tokens,
                "cost_usd": float(agg.cost_usd or 0) if agg else float(root.cost_usd or 0),
            }
        )
    return items, page_meta


async def get_overview_stats(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    start_at: datetime,
    agent_name: str | None,
    latency_scope: Literal["agent", "root", "llm"] = "agent",
    bucket_unit: Literal["hour", "day"] = "hour",
) -> dict[str, Any]:
    """按给定时间窗统计调用量、成功率、P50/P95 延迟（默认 ``span_kind='agent'``）、Token 与成本。"""
    base_filters: list[Any] = [AgentSpan.started_at >= start_at]
    if user_id is not None:
        base_filters.append(AgentSpan.user_id == user_id)
    if agent_name:
        base_filters.append(AgentSpan.agent_name == agent_name)

    if latency_scope == "root":
        latency_filters = [*base_filters, AgentSpan.parent_span_id.is_(None)]
    elif latency_scope == "llm":
        latency_filters = [*base_filters, AgentSpan.span_kind == "llm"]
    else:
        latency_filters = [*base_filters, AgentSpan.span_kind == "agent"]

    summary_row = (
        await session.execute(
            select(
                func.count(AgentSpan.id).label("total_spans"),
                func.count(func.distinct(AgentSpan.trace_id)).label("trace_count"),
                func.coalesce(func.sum(AgentSpan.input_tokens), 0).label("input_tokens"),
                func.coalesce(func.sum(AgentSpan.output_tokens), 0).label("output_tokens"),
                func.coalesce(func.sum(AgentSpan.cost_usd), 0).label("cost_usd"),
            ).where(*base_filters)
        )
    ).one()

    latency_row = (
        await session.execute(
            select(
                func.count(AgentSpan.id).label("scoped_calls"),
                func.sum(case((AgentSpan.status == "error", 1), else_=0)).label("scoped_errors"),
                func.percentile_cont(0.5).within_group(AgentSpan.duration_ms).label("p50_ms"),
                func.percentile_cont(0.95).within_group(AgentSpan.duration_ms).label("p95_ms"),
                func.avg(AgentSpan.duration_ms).label("avg_ms"),
            ).where(*latency_filters)
        )
    ).one()

    by_agent_rows = (
        await session.execute(
            select(
                AgentSpan.agent_name,
                func.count(AgentSpan.id).label("calls"),
                func.sum(case((AgentSpan.status == "error", 1), else_=0)).label("errors"),
                func.percentile_cont(0.5).within_group(AgentSpan.duration_ms).label("p50_ms"),
                func.percentile_cont(0.95).within_group(AgentSpan.duration_ms).label("p95_ms"),
                func.coalesce(func.sum(AgentSpan.input_tokens + AgentSpan.output_tokens), 0).label(
                    "total_tokens"
                ),
                func.coalesce(func.sum(AgentSpan.cost_usd), 0).label("cost_usd"),
            )
            .where(*base_filters, AgentSpan.agent_name.is_not(None))
            .group_by(AgentSpan.agent_name)
            .order_by(func.count(AgentSpan.id).desc())
        )
    ).all()

    bucket_col = func.date_trunc(bucket_unit, AgentSpan.started_at).label("bucket")
    series_rows = (
        await session.execute(
            select(
                bucket_col,
                func.count(AgentSpan.id).label("calls"),
                func.sum(case((AgentSpan.status == "error", 1), else_=0)).label("errors"),
                func.avg(AgentSpan.duration_ms).label("avg_duration_ms"),
                func.coalesce(func.sum(AgentSpan.cost_usd), 0).label("cost_usd"),
            )
            .where(*latency_filters)
            .group_by(bucket_col)
            .order_by(bucket_col.asc())
        )
    ).all()

    scoped_calls = int(latency_row.scoped_calls or 0)
    scoped_errors = int(latency_row.scoped_errors or 0)
    success_rate = (
        round((scoped_calls - scoped_errors) / scoped_calls, 4) if scoped_calls > 0 else None
    )

    return {
        "total_spans": int(summary_row.total_spans or 0),
        "trace_count": int(summary_row.trace_count or 0),
        "scoped_calls": scoped_calls,
        "scoped_errors": scoped_errors,
        "success_rate": success_rate,
        "p50_duration_ms": (
            round(float(latency_row.p50_ms), 1) if latency_row.p50_ms is not None else None
        ),
        "p95_duration_ms": (
            round(float(latency_row.p95_ms), 1) if latency_row.p95_ms is not None else None
        ),
        "avg_duration_ms": (
            round(float(latency_row.avg_ms), 1) if latency_row.avg_ms is not None else None
        ),
        "input_tokens": int(summary_row.input_tokens or 0),
        "output_tokens": int(summary_row.output_tokens or 0),
        "cost_usd": float(summary_row.cost_usd or 0),
        "by_agent": [
            {
                "agent_name": row.agent_name,
                "calls": int(row.calls or 0),
                "errors": int(row.errors or 0),
                "p50_duration_ms": round(float(row.p50_ms), 1) if row.p50_ms is not None else None,
                "p95_duration_ms": round(float(row.p95_ms), 1) if row.p95_ms is not None else None,
                "total_tokens": int(row.total_tokens or 0),
                "cost_usd": float(row.cost_usd or 0),
            }
            for row in by_agent_rows
        ],
        "series": [
            {
                "bucket": row.bucket.isoformat()
                if hasattr(row.bucket, "isoformat")
                else str(row.bucket),
                "calls": int(row.calls or 0),
                "errors": int(row.errors or 0),
                "avg_duration_ms": (
                    round(float(row.avg_duration_ms), 1) if row.avg_duration_ms is not None else 0.0
                ),
                "cost_usd": float(row.cost_usd or 0),
            }
            for row in series_rows
        ],
    }


__all__ = [
    "delete_expired_batch",
    "get_overview_stats",
    "get_trace_spans",
    "insert_spans_ignore_conflicts",
    "list_traces_two_stage",
]
