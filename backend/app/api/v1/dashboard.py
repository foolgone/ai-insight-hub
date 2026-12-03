"""Dashboard 聚合接口（P2-7）。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.database import get_db
from app.models import User
from app.schemas.dashboard import DashboardSummaryResponse
from app.services import dashboard_service

router = APIRouter()

READ_ROLES = ("platform_admin", "tenant_admin", "user", "viewer")


@router.get(
    "/summary",
    response_model=DashboardSummaryResponse,
    response_model_by_alias=False,
    summary="仪表盘聚合概览（统计卡 + 质量分布 + 近 N 天任务趋势 + 最近任务）",
)
async def get_dashboard_summary(
    datasource_id: uuid.UUID | None = Query(default=None),
    days: int = Query(default=7, ge=1, le=90),
    recent_limit: int = Query(default=5, ge=1, le=20),
    user: User = Depends(require_roles(*READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DashboardSummaryResponse:
    return await dashboard_service.get_summary(
        session,
        user=user,
        datasource_id=datasource_id,
        days=days,
        recent_limit=recent_limit,
    )
