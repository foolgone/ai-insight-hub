"""Dashboard 聚合服务（P2-7）。"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.repositories import dashboard as dashboard_repo
from app.schemas.dashboard import (
    DashboardCounts,
    DashboardSummaryResponse,
    DashboardTrendPoint,
    QualityDistributionItem,
)
from app.schemas.task import TaskListItem
from app.services import datasource_service

_QUALITY_LABELS: tuple[tuple[str, str], ...] = (
    ("excellent", "优秀"),
    ("good", "良好"),
    ("fair", "合格"),
    ("poor", "较差"),
)


def _utc_today_naive() -> datetime:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


async def get_summary(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID | None = None,
    days: int = 7,
    recent_limit: int = 5,
) -> DashboardSummaryResponse:
    """聚合 Dashboard 首屏所需指标、质量分布、近 N 天趋势与最近任务。"""
    knowledge_count = 0
    report_count = 0
    dist_counts = {"excellent": 0, "good": 0, "fair": 0, "poor": 0}

    if datasource_id is not None:
        # 归属与租户校验复用 datasource_service.get
        await datasource_service.get(session, user=user, datasource_id=datasource_id)
        knowledge_count = await dashboard_repo.count_knowledge(
            session, user=user, datasource_id=datasource_id
        )
        report_count = await dashboard_repo.count_reports(
            session, user=user, datasource_id=datasource_id
        )
        dist_counts = await dashboard_repo.quality_distribution(
            session, user=user, datasource_id=datasource_id
        )

    datasources_count = await dashboard_repo.count_datasources(session, user=user)
    tasks_count = await dashboard_repo.count_tasks(session, user=user)

    today = _utc_today_naive()
    since = today - timedelta(days=days - 1)
    by_day = await dashboard_repo.task_trend_by_day(session, user=user, since=since)

    trend: list[DashboardTrendPoint] = []
    for offset in range(days):
        day = since + timedelta(days=offset)
        date_str = day.strftime("%Y-%m-%d")
        trend.append(
            DashboardTrendPoint(
                date=date_str,
                name=day.strftime("%m-%d"),
                value=by_day.get(date_str, 0),
            )
        )

    tasks = await dashboard_repo.recent_tasks(session, user=user, limit=recent_limit)

    return DashboardSummaryResponse(
        counts=DashboardCounts(
            datasources=datasources_count,
            tasks=tasks_count,
            knowledge=knowledge_count,
            reports=report_count,
        ),
        quality_distribution=[
            QualityDistributionItem(key=key, name=label, value=dist_counts.get(key, 0))
            for key, label in _QUALITY_LABELS
        ],
        trend=trend,
        recent_tasks=[TaskListItem.model_validate(item) for item in tasks],
    )


__all__ = ["get_summary"]
