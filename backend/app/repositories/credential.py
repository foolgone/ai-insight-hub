"""用户凭据仓储（``user_llm_credentials`` 表的数据访问，只负责 SQL）。"""
from __future__ import annotations

import uuid

from sqlalchemy import select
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


__all__ = ["get_by_user_and_provider"]
