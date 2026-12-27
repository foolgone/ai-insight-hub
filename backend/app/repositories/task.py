"""任务仓储（``tasks`` 表的数据访问，只负责 SQL，不含状态机/归属规则）。"""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.pagination import PaginationParams
from app.models import Task, User
from app.repositories.pagination import paginate
from app.schemas.base import Pagination

SORTABLE: dict[str, InstrumentedAttribute] = {
    "created_at": Task.created_at,
    "status": Task.status,
}


async def get_by_id(session: AsyncSession, task_id: uuid.UUID) -> Task | None:
    return await session.get(Task, task_id)


async def get_status(session: AsyncSession, task_id: uuid.UUID) -> str | None:
    """轻量查询任务状态（绕开身份映射缓存，供任务控制检查取消态）。"""
    return await session.scalar(select(Task.status).where(Task.id == task_id))


async def summarize_since(session: AsyncSession, *, since: datetime) -> list[tuple[str, str, int]]:
    """平台级汇总自 ``since`` 起按 (task_type, status) 分组的任务数量。"""
    rows = (
        await session.execute(
            select(Task.task_type, Task.status, func.count())
            .where(Task.created_at >= since)
            .group_by(Task.task_type, Task.status)
        )
    ).all()
    return [(str(t), str(s), int(c)) for t, s, c in rows]


async def get_by_ids(session: AsyncSession, task_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, Task]:
    ids = list(task_ids)
    if not ids:
        return {}
    rows = await session.execute(select(Task).where(Task.id.in_(ids)))
    return {task.id: task for task in rows.scalars().all()}


async def list_tasks(
    session: AsyncSession,
    *,
    user: User,
    params: PaginationParams,
    datasource_id: uuid.UUID | None = None,
    task_type: str | None = None,
    status: str | None = None,
) -> tuple[list[Task], Pagination]:
    stmt = select(Task)
    if user.role != "admin":
        stmt = stmt.where(Task.user_id == user.id)
    if datasource_id is not None:
        stmt = stmt.where(Task.datasource_id == datasource_id)
    if task_type:
        stmt = stmt.where(Task.task_type == task_type)
    if status:
        stmt = stmt.where(Task.status == status)
    return await paginate(session, stmt, params, sortable=SORTABLE)


async def list_recent_for_stream(
    session: AsyncSession, *, user: User, limit: int = 50
) -> list[Task]:
    """SSE 进度流查询最近任务快照（admin 看全部，其余仅本人）。"""
    stmt = select(Task).order_by(Task.created_at.desc(), Task.id.asc()).limit(limit)
    if user.role != "admin":
        stmt = stmt.where(Task.user_id == user.id)
    return list((await session.execute(stmt)).scalars().all())


async def find_latest_for_report(session: AsyncSession, report_id: uuid.UUID) -> Task | None:
    """按 ``task.params.report_id`` 找报告对应的最新任务。"""
    return await session.scalar(
        select(Task)
        .where(
            Task.task_type == "report",
            Task.params["report_id"].astext == str(report_id),
        )
        .order_by(Task.created_at.desc())
        .limit(1)
    )


async def count_active_by_type(
    session: AsyncSession,
    *,
    datasource_id: uuid.UUID,
    task_type: str,
    active_statuses: Sequence[str],
) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(Task)
            .where(
                Task.datasource_id == datasource_id,
                Task.task_type == task_type,
                Task.status.in_(tuple(active_statuses)),
            )
        )
        or 0
    )


async def list_by_datasource_and_type(
    session: AsyncSession,
    *,
    datasource_id: uuid.UUID,
    task_type: str,
    limit: int,
) -> list[Task]:
    rows = await session.execute(
        select(Task)
        .where(
            Task.datasource_id == datasource_id,
            Task.task_type == task_type,
        )
        .order_by(Task.created_at.desc())
        .limit(limit)
    )
    return list(rows.scalars().all())


async def get_latest_completed(
    session: AsyncSession,
    *,
    datasource_id: uuid.UUID,
    task_type: str,
    completed_from: datetime | None = None,
    completed_to: datetime | None = None,
) -> Task | None:
    stmt = select(Task).where(
        Task.datasource_id == datasource_id,
        Task.task_type == task_type,
        Task.status == "completed",
    )
    if completed_from is not None:
        stmt = stmt.where(Task.completed_at >= completed_from)
    if completed_to is not None:
        stmt = stmt.where(Task.completed_at <= completed_to)
    return await session.scalar(stmt.order_by(Task.completed_at.desc()).limit(1))


async def find_running_for_raw(
    session: AsyncSession, *, raw_data_id: uuid.UUID, task_type: str
) -> Task | None:
    rows = await session.execute(
        select(Task)
        .where(
            Task.task_type == task_type,
            Task.status.in_(("pending", "running")),
            Task.params["raw_data_id"].astext == str(raw_data_id),
        )
        .order_by(Task.created_at.desc())
        .limit(1)
    )
    return rows.scalars().first()


async def list_recent_for_datasource(
    session: AsyncSession, datasource_id: uuid.UUID, *, limit: int = 10
) -> list[Task]:
    """查询指定数据源最近的异步处理任务。"""
    rows = await session.execute(
        select(Task)
        .where(Task.datasource_id == datasource_id)
        .order_by(Task.created_at.desc())
        .limit(limit)
    )
    return list(rows.scalars().all())


__all__ = [
    "SORTABLE",
    "count_active_by_type",
    "find_latest_for_report",
    "find_running_for_raw",
    "get_by_id",
    "get_by_ids",
    "get_latest_completed",
    "get_status",
    "list_by_datasource_and_type",
    "list_recent_for_datasource",
    "list_recent_for_stream",
    "list_tasks",
    "summarize_since",
]
