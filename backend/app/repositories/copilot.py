"""平台 Copilot 配置与会话消息仓储（Phase 5A）。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.copilot import CopilotConfig, CopilotMessage, CopilotSession


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def get_config(session: AsyncSession, user_id: uuid.UUID) -> CopilotConfig | None:
    return await session.scalar(select(CopilotConfig).where(CopilotConfig.user_id == user_id))


async def upsert_config(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    modules: dict[str, Any],
    sample_limit: int,
    max_steps: int,
) -> CopilotConfig:
    row = await get_config(session, user_id)
    if row is None:
        row = CopilotConfig(
            user_id=user_id,
            modules=modules,
            sample_limit=sample_limit,
            max_steps=max_steps,
        )
        session.add(row)
    else:
        row.modules = modules
        row.sample_limit = sample_limit
        row.max_steps = max_steps
        row.updated_at = _utc_now_naive()
    await session.flush()
    return row


async def get_session_by_scope(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    scope_type: str,
    scope_id: uuid.UUID,
) -> CopilotSession | None:
    return await session.scalar(
        select(CopilotSession).where(
            CopilotSession.user_id == user_id,
            CopilotSession.scope_type == scope_type,
            CopilotSession.scope_id == scope_id,
        )
    )


async def get_or_create_session(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    scope_type: str,
    scope_id: uuid.UUID,
    title: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> CopilotSession:
    row = await get_session_by_scope(
        session, user_id=user_id, scope_type=scope_type, scope_id=scope_id
    )
    if row is None:
        row = CopilotSession(
            user_id=user_id,
            scope_type=scope_type,
            scope_id=scope_id,
            title=title,
            metadata_=metadata or {},
        )
        session.add(row)
        await session.flush()
        return row
    if title and not row.title:
        row.title = title
    if metadata is not None:
        row.metadata_ = metadata
    row.updated_at = _utc_now_naive()
    await session.flush()
    return row


async def delete_session_by_scope(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    scope_type: str,
    scope_id: uuid.UUID,
) -> bool:
    result = await session.execute(
        delete(CopilotSession).where(
            CopilotSession.user_id == user_id,
            CopilotSession.scope_type == scope_type,
            CopilotSession.scope_id == scope_id,
        )
    )
    await session.flush()
    return bool(result.rowcount)


async def list_messages(
    session: AsyncSession,
    *,
    session_id: uuid.UUID,
    limit: int = 60,
) -> list[CopilotMessage]:
    rows = await session.execute(
        select(CopilotMessage)
        .where(CopilotMessage.session_id == session_id)
        .order_by(CopilotMessage.created_at.asc(), CopilotMessage.id.asc())
        .limit(limit)
    )
    return list(rows.scalars().all())


async def add_message(
    session: AsyncSession,
    *,
    session_id: uuid.UUID,
    role: str,
    content: str,
    tool_calls: list[dict[str, Any]] | None = None,
    citations: list[dict[str, Any]] | None = None,
    action_cards: list[dict[str, Any]] | None = None,
    token_usage: dict[str, Any] | None = None,
    model: str | None = None,
) -> CopilotMessage:
    msg = CopilotMessage(
        session_id=session_id,
        role=role,
        content=content,
        tool_calls=tool_calls or [],
        citations=citations or [],
        action_cards=action_cards or [],
        token_usage=token_usage or {},
        model=model,
    )
    session.add(msg)
    await session.flush()
    return msg


async def find_message_by_action_id(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    action_id: str,
    for_update: bool = False,
) -> tuple[CopilotSession, CopilotMessage, int] | None:
    """按 action_id 反查归属用户的会话、消息与卡片下标（用于确认/取消幂等锁定）。"""
    stmt = (
        select(CopilotSession, CopilotMessage)
        .join(CopilotMessage, CopilotMessage.session_id == CopilotSession.id)
        .where(
            CopilotSession.user_id == user_id,
            CopilotMessage.action_cards.contains([{"action_id": action_id}]),
        )
    )
    if for_update:
        stmt = stmt.with_for_update(of=CopilotMessage)
    row = (await session.execute(stmt)).first()
    if row is None:
        return None
    sess, msg = row[0], row[1]
    cards = list(msg.action_cards or [])
    for idx, card in enumerate(cards):
        if isinstance(card, dict) and card.get("action_id") == action_id:
            return sess, msg, idx
    return None


async def update_message_action_cards(
    session: AsyncSession,
    message: CopilotMessage,
    action_cards: list[dict[str, Any]],
) -> CopilotMessage:
    """替换持久化消息内的 action_cards 并 flush（避免原地变更 JSONB 未触发脏检测）。"""
    message.action_cards = [dict(c) for c in action_cards]
    await session.flush()
    return message


__all__ = [
    "add_message",
    "delete_session_by_scope",
    "find_message_by_action_id",
    "get_config",
    "get_or_create_session",
    "get_session_by_scope",
    "list_messages",
    "update_message_action_cards",
    "upsert_config",
]
