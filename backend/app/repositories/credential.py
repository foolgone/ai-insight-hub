"""用户凭据仓储（``user_llm_credentials`` 表的数据访问，只负责 SQL）。"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UserLLMCredential


async def get_by_user_and_provider(
    session: AsyncSession, *, user_id: uuid.UUID, provider: str
) -> UserLLMCredential | None:
    return await session.scalar(
        select(UserLLMCredential).where(
            UserLLMCredential.user_id == user_id,
            UserLLMCredential.provider == provider,
        )
    )


async def delete_by_user_and_provider(
    session: AsyncSession, *, user_id: uuid.UUID, provider: str
) -> bool:
    result = await session.execute(
        delete(UserLLMCredential).where(
            UserLLMCredential.user_id == user_id,
            UserLLMCredential.provider == provider,
        )
    )
    return bool(result.rowcount)


async def mark_invalid_if_active(
    session: AsyncSession, *, user_id: uuid.UUID, provider: str, updated_at: datetime
) -> bool:
    result = await session.execute(
        update(UserLLMCredential)
        .where(
            UserLLMCredential.user_id == user_id,
            UserLLMCredential.provider == provider,
            UserLLMCredential.status != "invalid",
        )
        .values(status="invalid", updated_at=updated_at)
    )
    return bool(result.rowcount)


__all__ = [
    "delete_by_user_and_provider",
    "get_by_user_and_provider",
    "mark_invalid_if_active",
]
