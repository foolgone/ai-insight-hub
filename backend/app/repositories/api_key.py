"""API Key 仓储（``api_keys`` 表数据访问，只含 SQL 不含业务校验）。"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ApiKey


async def add(session: AsyncSession, api_key: ApiKey) -> ApiKey:
    """持久化新建 API Key 并刷新服务端默认值。"""
    session.add(api_key)
    await session.flush()
    await session.refresh(api_key)
    return api_key


async def get_by_hash(session: AsyncSession, key_hash: str) -> ApiKey | None:
    """按 SHA-256 哈希查询 API Key。"""
    stmt = select(ApiKey).where(ApiKey.key_hash == key_hash)
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_id_for_user(
    session: AsyncSession,
    *,
    key_id: uuid.UUID,
    user_id: uuid.UUID,
) -> ApiKey | None:
    """查询归属于指定用户的 API Key。"""
    stmt = select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_by_user(session: AsyncSession, user_id: uuid.UUID) -> list[ApiKey]:
    """按状态（启用优先）与创建时间倒序返回用户全部 API Key。"""
    stmt = (
        select(ApiKey)
        .where(ApiKey.user_id == user_id)
        .order_by(ApiKey.is_active.desc(), ApiKey.created_at.desc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def count_active_by_user(session: AsyncSession, user_id: uuid.UUID) -> int:
    """统计用户当前处于启用状态的 API Key 数量。"""
    stmt = (
        select(func.count())
        .select_from(ApiKey)
        .where(ApiKey.user_id == user_id, ApiKey.is_active.is_(True))
    )
    return int((await session.execute(stmt)).scalar_one() or 0)


async def touch_usage(
    session: AsyncSession,
    *,
    key_id: uuid.UUID,
    used_at: datetime,
) -> None:
    """原子累加使用次数并刷新最近使用时间。"""
    stmt = (
        update(ApiKey)
        .where(ApiKey.id == key_id)
        .values(
            usage_count=func.coalesce(ApiKey.usage_count, 0) + 1,
            last_used_at=used_at,
        )
    )
    await session.execute(stmt)


__all__ = [
    "add",
    "count_active_by_user",
    "get_by_hash",
    "get_by_id_for_user",
    "list_by_user",
    "touch_usage",
]
