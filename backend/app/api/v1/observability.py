"""可观测与全链路追踪 API（Phase 3A）。"""
from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import pagination_params, require_roles, require_scopes
from app.core.database import get_db
from app.core.pagination import PaginationParams
from app.models import User
from app.schemas.base import Page
from app.schemas.observability import (
    LatencyScope,
    ObservabilityOverviewRead,
    PromoteTraceDatasetItemRequest,
    PromoteTraceDatasetItemResponse,
    SpanStatus,
    TraceDetailRead,
    TraceListItem,
)
from app.services import observability_service as service

router = APIRouter()

READ_ROLES = ("admin", "user", "viewer")
WRITE_ROLES = ("admin", "user")


@router.get(
    "/overview",
    response_model=ObservabilityOverviewRead,
    response_model_by_alias=False,
    summary="Agent 监控概览（成功率/P50-P95/Token/成本）",
)
async def get_observability_overview(
    hours: int = Query(24, ge=1, le=24 * 90),
    agent_name: str | None = Query(None, max_length=64),
    latency_scope: LatencyScope = Query("agent"),
    user_id: uuid.UUID | None = Query(None),
    user: User = Depends(require_scopes("obs:read", roles=READ_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ObservabilityOverviewRead:
    return await service.get_overview(
        db,
        user=user,
        hours=hours,
        agent_name=agent_name,
        latency_scope=latency_scope,
        filter_user_id=user_id,
    )


@router.get(
    "/traces",
    response_model=Page[TraceListItem],
    response_model_by_alias=False,
    summary="两阶段分页检索链路 Trace 列表",
)
async def list_observability_traces(
    agent_name: str | None = Query(None, max_length=64),
    status: SpanStatus | None = Query(None),
    task_id: uuid.UUID | None = Query(None),
    rag_trace_id: uuid.UUID | None = Query(None),
    min_duration_ms: int | None = Query(None, ge=0),
    q: str | None = Query(None, max_length=120),
    start_at: datetime | None = Query(None),
    end_at: datetime | None = Query(None),
    user_id: uuid.UUID | None = Query(None),
    params: PaginationParams = Depends(pagination_params),
    user: User = Depends(require_scopes("obs:read", roles=READ_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> Page[TraceListItem]:
    items, page_meta = await service.list_traces(
        db,
        user=user,
        agent_name=agent_name,
        status=status,
        task_id=task_id,
        rag_trace_id=rag_trace_id,
        min_duration_ms=min_duration_ms,
        q=q,
        start_at=start_at,
        end_at=end_at,
        filter_user_id=user_id,
        params=params,
    )
    return Page(items=items, pagination=page_meta)


@router.get(
    "/traces/{trace_id}",
    response_model=TraceDetailRead,
    response_model_by_alias=False,
    summary="获取单条 Trace 完整 Span 树详情",
)
async def get_observability_trace_detail(
    trace_id: uuid.UUID,
    user: User = Depends(require_scopes("obs:read", roles=READ_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> TraceDetailRead:
    return await service.get_trace_detail(db, user=user, trace_id=trace_id)


@router.post(
    "/traces/{trace_id}/promote-dataset-item",
    response_model=PromoteTraceDatasetItemResponse,
    response_model_by_alias=False,
    summary="将线上/任务 Trace 一键回流沉淀到 QA 数据集草稿",
)
async def promote_trace_to_dataset_item(
    trace_id: uuid.UUID,
    payload: PromoteTraceDatasetItemRequest,
    user: User = Depends(require_roles(*WRITE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> PromoteTraceDatasetItemResponse:
    return await service.promote_trace_to_dataset_item(
        db, user=user, trace_id=trace_id, payload=payload
    )


__all__ = ["router"]
