"""第三方 RAG 被测目标配置 ORM（Phase 4 1A）。

- ``rag_targets``：保存第三方 RAG HTTP 接口连接、请求模板、JSON/SSE 提取路径及探针能力状态；
- 请求 Headers（如 Authorization / API Key）使用 Fernet 密文存于 ``encrypted_headers``，
  界面仅返回脱敏后的 ``header_keys_preview``。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.models.base import Base

_EMPTY_ARRAY = text("'[]'::jsonb")
_EMPTY_OBJECT = text("'{}'::jsonb")
_DEFAULT_REQ_TEMPLATE = text('\'{"query": "{{query}}"}\'::jsonb')


class RagTarget(Base):
    """第三方 RAG 被测目标配置。"""

    __tablename__ = "rag_targets"
    __table_args__ = (
        CheckConstraint(
            "env_tag IN ('dev', 'staging', 'production')",
            name="rag_target_env_tag_valid",
        ),
        CheckConstraint(
            "preset_type IN ('custom', 'dify', 'fastgpt', 'weknora', 'openai_compatible')",
            name="rag_target_preset_type_valid",
        ),
        CheckConstraint("http_method IN ('POST', 'GET')", name="rag_target_http_method_valid"),
        CheckConstraint(
            "response_format IN ('json', 'sse')", name="rag_target_response_format_valid"
        ),
        CheckConstraint(
            "detected_capability IN ('unknown', 'blackbox', 'graybox')",
            name="rag_target_capability_valid",
        ),
        Index("uk_rag_targets_user_name", "user_id", "name", unique=True),
        Index("idx_rag_targets_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    env_tag: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'staging'")
    )
    preset_type: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'custom'")
    )
    endpoint_url: Mapped[str] = mapped_column(String(500), nullable=False)
    http_method: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default=text("'POST'")
    )
    encrypted_headers: Mapped[str | None] = mapped_column(Text)
    header_keys_preview: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, nullable=False, server_default=_EMPTY_ARRAY
    )
    request_template: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=_DEFAULT_REQ_TEMPLATE
    )
    response_format: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'json'")
    )
    answer_path: Mapped[str] = mapped_column(
        String(200), nullable=False, server_default=text("'answer'")
    )
    contexts_path: Mapped[str | None] = mapped_column(String(200))
    context_field_map: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=_EMPTY_OBJECT
    )
    sse_event_filter: Mapped[str | None] = mapped_column(String(64))
    timeout_seconds: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("30.0")
    )
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    detected_capability: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'unknown'")
    )
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_test_status: Mapped[str | None] = mapped_column(String(20))
    last_test_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


__all__ = ["RagTarget"]
