"""用户仓储（``users`` 表的数据访问，只负责 SQL，不含密码/令牌/审计规则）。"""
from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User


async def get_by_id(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await session.get(User, user_id)


async def get_active_by_email(session: AsyncSession, email: str) -> User | None:
    normalized = email.strip().lower()
    stmt = select(User).where(func.lower(User.email) == normalized, User.deleted_at.is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def add(session: AsyncSession, user: User) -> User:
    session.add(user)
    await session.flush()
    await session.refresh(user)
    return user


__all__ = ["add", "get_active_by_email", "get_by_id"]
