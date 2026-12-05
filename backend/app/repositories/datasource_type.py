"""数据源类型字典仓储（``datasource_types`` 表的数据访问，只负责 SQL）。"""
from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DataSource, DataSourceType


async def has_any_for_user(session: AsyncSession, user_id: uuid.UUID) -> bool:
    exists = await session.scalar(
        select(DataSourceType.id).where(DataSourceType.owner_user_id == user_id).limit(1)
    )
    return exists is not None


async def seed_defaults(
    session: AsyncSession,
    user_id: uuid.UUID,
    defaults: Sequence[tuple[str, str, int]],
) -> None:
    stmt = (
        pg_insert(DataSourceType)
        .values(
            [
                {
                    "owner_user_id": user_id,
                    "code": code,
                    "label": label,
                    "sort_order": sort_order,
                    "is_system": True,
                    "is_active": True,
                }
                for code, label, sort_order in defaults
            ]
        )
        .on_conflict_do_nothing(index_elements=["owner_user_id", "code"])
    )
    await session.execute(stmt)
    await session.flush()


async def count_usage(session: AsyncSession, user_id: uuid.UUID, code: str) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(DataSource)
            .where(
                DataSource.user_id == user_id,
                DataSource.type == code,
                DataSource.deleted_at.is_(None),
            )
        )
        or 0
    )


async def count_active(session: AsyncSession, user_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(DataSourceType)
            .where(
                DataSourceType.owner_user_id == user_id,
                DataSourceType.is_active.is_(True),
            )
        )
        or 0
    )


async def list_with_usage(
    session: AsyncSession, *, user_id: uuid.UUID, include_inactive: bool = False
) -> list[tuple[DataSourceType, int]]:
    stmt = (
        select(DataSourceType, func.count(DataSource.id))
        .outerjoin(
            DataSource,
            and_(
                DataSource.type == DataSourceType.code,
                DataSource.user_id == user_id,
                DataSource.deleted_at.is_(None),
            ),
        )
        .where(DataSourceType.owner_user_id == user_id)
        .group_by(DataSourceType.id)
        .order_by(DataSourceType.sort_order.asc(), DataSourceType.created_at.asc())
    )
    if not include_inactive:
        stmt = stmt.where(DataSourceType.is_active.is_(True))
    rows = (await session.execute(stmt)).all()
    return [(row[0], int(row[1])) for row in rows]


async def get_by_id_for_user(
    session: AsyncSession, user_id: uuid.UUID, type_id: uuid.UUID
) -> DataSourceType | None:
    return await session.scalar(
        select(DataSourceType).where(
            DataSourceType.id == type_id,
            DataSourceType.owner_user_id == user_id,
        )
    )


async def get_by_code_for_user(
    session: AsyncSession, user_id: uuid.UUID, code: str
) -> DataSourceType | None:
    return await session.scalar(
        select(DataSourceType).where(
            DataSourceType.owner_user_id == user_id,
            DataSourceType.code == code,
        )
    )


async def max_sort_order(session: AsyncSession, user_id: uuid.UUID) -> int:
    current = await session.scalar(
        select(func.max(DataSourceType.sort_order)).where(DataSourceType.owner_user_id == user_id)
    )
    return int(current or 0)


async def code_exists_for_user(session: AsyncSession, user_id: uuid.UUID, code: str) -> bool:
    exists = await session.scalar(
        select(DataSourceType.id).where(
            DataSourceType.owner_user_id == user_id,
            DataSourceType.code == code,
        )
    )
    return exists is not None


async def add(session: AsyncSession, row: DataSourceType) -> DataSourceType:
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return row


__all__ = [
    "add",
    "code_exists_for_user",
    "count_active",
    "count_usage",
    "get_by_code_for_user",
    "get_by_id_for_user",
    "has_any_for_user",
    "list_with_usage",
    "max_sort_order",
    "seed_defaults",
]
