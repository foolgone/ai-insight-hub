"""平台可配置交互式 Copilot ORM 模型（Phase 5A，迁移 034）。

三张表：
- ``copilot_configs``：每用户一套模块开关、权限档位、补充指令与预算配置；
- ``copilot_sessions``：按 ``(user_id, scope_type, scope_id)`` 唯一绑定业务对象
  （``cleaning_datasource`` / ``rag_run``）独立留存对话历史；
- ``copilot_messages``：会话内多轮消息、工具轨迹、可点击证据锚点与确认卡片。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.models.base import Base

_EMPTY_OBJECT = text("'{}'::jsonb")
_EMPTY_ARRAY = text("'[]'::jsonb")


class CopilotConfig(Base):
    """用户级 Copilot 模块与偏好配置。"""

    __tablename__ = "copilot_configs"
    __table_args__ = (
        CheckConstraint("sample_limit >= 5 AND sample_limit <= 50", name="sample_limit_range"),
        CheckConstraint("max_steps >= 1 AND max_steps <= 10", name="max_steps_range"),
        Index("uk_copilot_configs_user_id", "user_id", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    modules: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=_EMPTY_OBJECT
    )
    sample_limit: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("20"))
    max_steps: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("6"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CopilotSession(Base):
    """绑定单个业务对象的独立 Copilot 对话历史。"""

    __tablename__ = "copilot_sessions"
    __table_args__ = (
        CheckConstraint(
            "scope_type IN ('cleaning_datasource', 'rag_run')",
            name="scope_type_valid",
        ),
        Index(
            "uk_copilot_sessions_user_scope",
            "user_id",
            "scope_type",
            "scope_id",
            unique=True,
        ),
        Index("idx_copilot_sessions_updated", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    scope_type: Mapped[str] = mapped_column(String(40), nullable=False)
    scope_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    title: Mapped[str | None] = mapped_column(String(200))
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=_EMPTY_OBJECT
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CopilotMessage(Base):
    """Copilot 会话内的单条消息、工具轨迹与证据锚点。"""

    __tablename__ = "copilot_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="role_valid"),
        Index("idx_copilot_messages_session_created", "session_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("copilot_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=_EMPTY_ARRAY
    )
    citations: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=_EMPTY_ARRAY
    )
    action_cards: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=_EMPTY_ARRAY
    )
    token_usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=_EMPTY_OBJECT
    )
    model: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


__all__ = ["CopilotConfig", "CopilotMessage", "CopilotSession"]
