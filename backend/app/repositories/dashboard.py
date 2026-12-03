"""Dashboard 聚合仓储（P2-7）：纯 SQL 聚合，避免前端拉取 100 条截断。"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Date, Float, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import apply_tenant_filter
from app.models import AnalysisResult, DataSource, KnowledgeBase, Report, Task, User


async def count_datasources(session: AsyncSession, *, user: User) -> int:
    stmt = select(func.count()).select_from(DataSource).where(DataSource.deleted_at.is_(None))
    stmt = apply_tenant_filter(stmt, DataSource, user)
    if user.role != "platform_admin":
        stmt = stmt.where(DataSource.user_id == user.id)
    return int(await session.scalar(stmt) or 0)


async def count_tasks(session: AsyncSession, *, user: User) -> int:
    stmt = select(func.count()).select_from(Task)
    stmt = apply_tenant_filter(stmt, Task, user)
    if user.role != "platform_admin":
        stmt = stmt.where(Task.user_id == user.id)
    return int(await session.scalar(stmt) or 0)


async def count_knowledge(session: AsyncSession, *, user: User, datasource_id: uuid.UUID) -> int:
    stmt = (
        select(func.count())
        .select_from(KnowledgeBase)
        .where(KnowledgeBase.datasource_id == datasource_id)
    )
    stmt = apply_tenant_filter(stmt, KnowledgeBase, user)
    return int(await session.scalar(stmt) or 0)


async def count_reports(session: AsyncSession, *, user: User, datasource_id: uuid.UUID) -> int:
    stmt = select(func.count()).select_from(Report).where(Report.datasource_id == datasource_id)
    stmt = apply_tenant_filter(stmt, Report, user)
    return int(await session.scalar(stmt) or 0)


async def quality_distribution(
    session: AsyncSession, *, user: User, datasource_id: uuid.UUID
) -> dict[str, int]:
    """按 0-100 总分统计 4 档质量分布（与前端 QUALITY_LEVELS 阈值一致）。"""
    score = cast(AnalysisResult.result["overall_score"].astext, Float)
    stmt = select(
        func.coalesce(func.sum(case((score >= 90, 1), else_=0)), 0).label("excellent"),
        func.coalesce(func.sum(case(((score >= 75) & (score < 90), 1), else_=0)), 0).label("good"),
        func.coalesce(func.sum(case(((score >= 60) & (score < 75), 1), else_=0)), 0).label("fair"),
        func.coalesce(func.sum(case((score < 60, 1), else_=0)), 0).label("poor"),
    ).where(
        AnalysisResult.datasource_id == datasource_id,
        AnalysisResult.analysis_type == "quality",
    )
    stmt = apply_tenant_filter(stmt, AnalysisResult, user)
    row = (await session.execute(stmt)).one()
    return {
        "excellent": int(row.excellent or 0),
        "good": int(row.good or 0),
        "fair": int(row.fair or 0),
        "poor": int(row.poor or 0),
    }


async def task_trend_by_day(
    session: AsyncSession, *, user: User, since: datetime
) -> dict[str, int]:
    """按自然日统计 ``since`` 以来的任务数，返回 ``{'YYYY-MM-DD': count}``。"""
    day_col = cast(Task.created_at, Date)
    stmt = (
        select(day_col.label("day"), func.count().label("cnt"))
        .where(Task.created_at >= since)
        .group_by(day_col)
    )
    stmt = apply_tenant_filter(stmt, Task, user)
    if user.role != "platform_admin":
        stmt = stmt.where(Task.user_id == user.id)
    rows = (await session.execute(stmt)).all()
    return {str(row.day): int(row.cnt or 0) for row in rows if row.day is not None}


async def recent_tasks(session: AsyncSession, *, user: User, limit: int = 5) -> list[Task]:
    stmt = select(Task).order_by(Task.created_at.desc(), Task.id.asc()).limit(limit)
    stmt = apply_tenant_filter(stmt, Task, user)
    if user.role != "platform_admin":
        stmt = stmt.where(Task.user_id == user.id)
    return list((await session.execute(stmt)).scalars().all())


__all__ = [
    "count_datasources",
    "count_knowledge",
    "count_reports",
    "count_tasks",
    "quality_distribution",
    "recent_tasks",
    "task_trend_by_day",
]
