"""第三方身份绑定仓储（``user_identities`` 表的数据访问，只负责 SQL）。"""
from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UserIdentity


async def get_by_provider_uid(
    session: AsyncSession, *, provider: str, provider_user_id: str
) -> UserIdentity | None:
    return await session.scalar(
        select(UserIdentity).where(
            UserIdentity.provider == provider,
            UserIdentity.provider_user_id == provider_user_id,
        )
    )


async def get_by_user_and_provider(
    session: AsyncSession, *, user_id: uuid.UUID, provider: str
) -> UserIdentity | None:
    return await session.scalar(
        select(UserIdentity).where(
            UserIdentity.user_id == user_id,
            UserIdentity.provider == provider,
        )
    )


async def list_by_user(session: AsyncSession, user_id: uuid.UUID) -> list[UserIdentity]:
    rows = await session.scalars(
        select(UserIdentity)
        .where(UserIdentity.user_id == user_id)
        .order_by(UserIdentity.created_at.asc())
    )
    return list(rows.all())


async def count_by_user(session: AsyncSession, user_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(UserIdentity).where(UserIdentity.user_id == user_id)
        )
        or 0
    )


async def add(session: AsyncSession, identity: UserIdentity) -> UserIdentity:
    session.add(identity)
    await session.flush()
    await session.refresh(identity)
    return identity


async def delete(session: AsyncSession, identity: UserIdentity) -> None:
    await session.delete(identity)
    await session.flush()


__all__ = [
    "add",
    "count_by_user",
    "delete",
    "get_by_provider_uid",
    "get_by_user_and_provider",
    "list_by_user",
]
