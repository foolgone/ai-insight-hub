"""数据源仓储（``datasources`` 表的数据访问，只负责 SQL，不含配额/归属/审计规则）。"""
from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.pagination import PaginationParams
from app.models import (
    AnalysisResult,
    CleanedData,
    DataSource,
    KnowledgeBase,
    RawData,
    Report,
    Task,
    User,
)
from app.repositories.pagination import paginate
from app.schemas.base import Pagination

SORTABLE: dict[str, InstrumentedAttribute] = {
    "created_at": DataSource.created_at,
    "name": DataSource.name,
}

_RELATED_MODELS = (RawData, CleanedData, AnalysisResult, KnowledgeBase, Report, Task)


async def get_by_id(session: AsyncSession, datasource_id: uuid.UUID) -> DataSource | None:
    return await session.get(DataSource, datasource_id)


async def count_active_by_user(session: AsyncSession, user_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(DataSource)
            .where(
                DataSource.user_id == user_id,
                DataSource.deleted_at.is_(None),
            )
        )
        or 0
    )


async def add(session: AsyncSession, datasource: DataSource) -> DataSource:
    session.add(datasource)
    await session.flush()
    await session.refresh(datasource)
    return datasource


async def list_datasources(
    session: AsyncSession,
    *,
    user: User,
    params: PaginationParams,
    status: str | None = None,
    data_source_type: str | None = None,
    search: str | None = None,
) -> tuple[list[DataSource], Pagination]:
    stmt = select(DataSource).where(DataSource.deleted_at.is_(None))
    if user.role != "admin":
        stmt = stmt.where(DataSource.user_id == user.id)
    if status:
        stmt = stmt.where(DataSource.status == status)
    if data_source_type:
        stmt = stmt.where(DataSource.type == data_source_type)
    keyword = (search or "").strip()
    if keyword:
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        stmt = stmt.where(
            DataSource.name.ilike(pattern, escape="\\")
            | DataSource.description.ilike(pattern, escape="\\")
        )
    return await paginate(session, stmt, params, sortable=SORTABLE)


async def count_related_records(session: AsyncSession, datasource_id: uuid.UUID) -> int:
    """单次 SQL 汇总 6 张关联表记录总数（force 删除审计用，6 次往返收敛为 1 次）。"""
    subqueries = [
        select(func.count())
        .select_from(model)
        .where(getattr(model, "datasource_id") == datasource_id)
        .scalar_subquery()
        for model in _RELATED_MODELS
        if getattr(model, "datasource_id", None) is not None
    ]
    if not subqueries:
        return 0
    row = (await session.execute(select(*subqueries))).one()
    return sum(int(val or 0) for val in row)


async def delete(session: AsyncSession, datasource: DataSource) -> None:
    await session.delete(datasource)


async def find_preferred_kb_datasource_id(session: AsyncSession, *, user: User) -> uuid.UUID | None:
    """选当前用户下拥有启用知识最多的最近数据源。"""
    stmt = (
        select(DataSource.id)
        .join(KnowledgeBase, KnowledgeBase.datasource_id == DataSource.id)
        .where(
            DataSource.deleted_at.is_(None),
            KnowledgeBase.status == "active",
        )
        .group_by(DataSource.id, DataSource.created_at)
        .order_by(func.count(KnowledgeBase.id).desc(), DataSource.created_at.desc())
        .limit(1)
    )
    if user.role != "admin":
        stmt = stmt.where(DataSource.user_id == user.id)
    return await session.scalar(stmt)


async def find_latest_active_id(session: AsyncSession, *, user: User) -> uuid.UUID | None:
    """选当前用户下最近一个未删除数据源。"""
    stmt = (
        select(DataSource.id)
        .where(DataSource.deleted_at.is_(None))
        .order_by(DataSource.created_at.desc())
        .limit(1)
    )
    if user.role != "admin":
        stmt = stmt.where(DataSource.user_id == user.id)
    return await session.scalar(stmt)


__all__ = [
    "SORTABLE",
    "add",
    "count_active_by_user",
    "count_related_records",
    "delete",
    "find_latest_active_id",
    "find_preferred_kb_datasource_id",
    "get_by_id",
    "list_datasources",
]
