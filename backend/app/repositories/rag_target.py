"""``rag_targets`` 仓储（Phase 4 1A）。

只负责 SQL，不包含加解密、试跑编排或归属校验。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.pagination import PaginationParams
from app.models import RagTarget
from app.repositories.pagination import paginate
from app.schemas.base import Pagination

SORTABLE: Mapping[str, InstrumentedAttribute] = {
    "created_at": RagTarget.created_at,
    "updated_at": RagTarget.updated_at,
    "name": RagTarget.name,
}


async def add_target(session: AsyncSession, target: RagTarget) -> RagTarget:
    session.add(target)
    await session.flush()
    await session.refresh(target)
    return target


async def get_target(session: AsyncSession, target_id: uuid.UUID) -> RagTarget | None:
    return await session.get(RagTarget, target_id)


async def get_by_user_and_name(
    session: AsyncSession, *, user_id: uuid.UUID, name: str
) -> RagTarget | None:
    return await session.scalar(
        select(RagTarget).where(RagTarget.user_id == user_id, RagTarget.name == name)
    )


async def list_targets(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    env_tag: str | None = None,
    params: PaginationParams,
) -> tuple[list[RagTarget], Pagination]:
    stmt: Select = select(RagTarget)
    if user_id is not None:
        stmt = stmt.where(RagTarget.user_id == user_id)
    if env_tag:
        stmt = stmt.where(RagTarget.env_tag == env_tag)
    return await paginate(session, stmt, params, sortable=SORTABLE)


async def delete_target(session: AsyncSession, target: RagTarget) -> None:
    await session.delete(target)
    await session.flush()


__all__ = [
    "SORTABLE",
    "add_target",
    "delete_target",
    "get_by_user_and_name",
    "get_target",
    "list_targets",
]
