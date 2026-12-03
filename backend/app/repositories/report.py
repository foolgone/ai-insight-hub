"""报告仓储（``reports`` 表的数据访问，只负责 SQL，不含权限/渲染/存储逻辑）。"""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.pagination import PaginationParams
from app.core.tenancy import apply_tenant_filter
from app.models import Report, User
from app.repositories.pagination import paginate
from app.schemas.base import Pagination

SORTABLE: dict[str, InstrumentedAttribute] = {
    "created_at": Report.created_at,
    "completed_at": Report.completed_at,
}


async def get_by_id(session: AsyncSession, report_id: uuid.UUID) -> Report | None:
    return await session.get(Report, report_id)


async def list_reports(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID,
    params: PaginationParams,
    report_type: str | None = None,
    status: str | None = None,
) -> tuple[list[Report], Pagination]:
    stmt = select(Report).where(Report.datasource_id == datasource_id)
    stmt = apply_tenant_filter(stmt, Report, user)
    if report_type:
        stmt = stmt.where(Report.report_type == report_type)
    if status:
        stmt = stmt.where(Report.status == status)
    return await paginate(session, stmt, params, sortable=SORTABLE)


async def delete(session: AsyncSession, report: Report) -> None:
    await session.delete(report)
    await session.flush()


__all__ = ["SORTABLE", "delete", "get_by_id", "list_reports"]
