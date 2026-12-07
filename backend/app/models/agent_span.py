"""Agent / RAG 统一链路追踪 Span 模型（迁移 032，Phase 3A）。"""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.models.base import Base

_EMPTY_OBJECT = text("'{}'::jsonb")


class AgentSpan(Base):
    """全链路可观测 Span（任务 → Workflow → Agent → Retrieval / Tool → LLM）。"""

    __tablename__ = "agent_spans"
    __table_args__ = (
        CheckConstraint(
            "span_kind IN ('workflow', 'agent', 'retrieval', 'llm', 'tool')",
            name="agent_span_kind_valid",
        ),
        CheckConstraint(
            "status IN ('ok', 'error', 'cancelled')",
            name="agent_span_status_valid",
        ),
        Index("uk_agent_spans_trace_span", "trace_id", "span_id", unique=True),
        Index(
            "idx_agent_spans_root_user_started",
            "user_id",
            "started_at",
            postgresql_where=text("parent_span_id IS NULL"),
        ),
        Index("idx_agent_spans_trace_started", "trace_id", "started_at"),
        Index(
            "idx_agent_spans_rag_trace_id",
            "rag_trace_id",
            postgresql_where=text("rag_trace_id IS NOT NULL"),
        ),
        Index("idx_agent_spans_agent_status_started", "agent_name", "status", "started_at"),
        Index("idx_agent_spans_task_id", "task_id"),
        Index("idx_agent_spans_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    trace_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    span_id: Mapped[str] = mapped_column(String(32), nullable=False)
    parent_span_id: Mapped[str | None] = mapped_column(String(32))
    task_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    rag_trace_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    datasource_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("data_sources.id", ondelete="SET NULL")
    )
    span_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    agent_name: Mapped[str | None] = mapped_column(String(64))
    model: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'ok'"))
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ended_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 8), nullable=False, server_default=text("0")
    )
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=_EMPTY_OBJECT
    )
    input_payload: Mapped[str | None] = mapped_column(Text)
    output_payload: Mapped[str | None] = mapped_column(Text)
    payload_captured: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    payload_truncated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    error_type: Mapped[str | None] = mapped_column(String(120))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


__all__ = ["AgentSpan"]
