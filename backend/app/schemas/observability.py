"""可观测与链路追踪 Pydantic Schemas（Phase 3A）。"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from app.schemas.base import BaseSchema

LatencyScope = Literal["agent", "root", "llm"]
SpanKind = Literal["workflow", "agent", "retrieval", "llm", "tool"]
SpanStatus = Literal["ok", "error", "cancelled"]


class AgentSpanRead(BaseSchema):
    id: uuid.UUID
    trace_id: uuid.UUID
    span_id: str
    parent_span_id: str | None = None
    task_id: uuid.UUID | None = None
    rag_trace_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    datasource_id: uuid.UUID | None = None
    span_kind: str
    name: str
    agent_name: str | None = None
    model: str | None = None
    status: str
    started_at: datetime
    ended_at: datetime
    duration_ms: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    attributes: dict[str, Any] = Field(default_factory=dict)
    input_payload: str | None = None
    output_payload: str | None = None
    payload_captured: bool
    payload_truncated: bool
    error_type: str | None = None
    error_message: str | None = None


class TraceListItem(BaseSchema):
    trace_id: uuid.UUID
    root_span_id: str
    name: str
    span_kind: str
    agent_name: str | None = None
    model: str | None = None
    status: str
    task_id: uuid.UUID | None = None
    rag_trace_id: uuid.UUID | None = None
    has_rag: bool = False
    user_id: uuid.UUID | None = None
    started_at: datetime
    ended_at: datetime
    duration_ms: int
    span_count: int
    error_count: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class TraceDetailRead(BaseSchema):
    trace_id: uuid.UUID
    root_span: AgentSpanRead | None = None
    span_count: int
    error_count: int
    total_duration_ms: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    spans: list[AgentSpanRead] = Field(default_factory=list)


class AgentStatsBucket(BaseSchema):
    agent_name: str
    calls: int
    errors: int
    p50_duration_ms: float | None = None
    p95_duration_ms: float | None = None
    total_tokens: int
    cost_usd: float


class TimeSeriesPoint(BaseSchema):
    bucket: str
    calls: int
    errors: int
    avg_duration_ms: float
    cost_usd: float


class ObservabilityOverviewRead(BaseSchema):
    hours: int
    latency_scope: LatencyScope
    total_spans: int
    trace_count: int
    scoped_calls: int
    scoped_errors: int
    success_rate: float | None = None
    p50_duration_ms: float | None = None
    p95_duration_ms: float | None = None
    avg_duration_ms: float | None = None
    input_tokens: int
    output_tokens: int
    cost_usd: float
    by_agent: list[AgentStatsBucket] = Field(default_factory=list)
    series: list[TimeSeriesPoint] = Field(default_factory=list)


class PromoteEvidenceInput(BaseSchema):
    """Trace 回流候选证据输入，统一映射至 QaDatasetItem.gold_evidence.evidence_text。"""

    document_id: str | None = Field(default=None, max_length=200)
    chunk_id: str | None = Field(default=None, max_length=200)
    evidence_text: str | None = Field(default=None, max_length=5000)
    content: str | None = Field(default=None, max_length=5000)
    page_number: int | None = Field(default=None, ge=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class PromoteTraceDatasetItemRequest(BaseSchema):
    dataset_id: uuid.UUID
    version_id: uuid.UUID | None = None
    auto_create_draft: bool = True
    rag_trace_id: uuid.UUID | None = None
    query: str | None = Field(default=None, max_length=10000)
    gold_answer: str | None = Field(default=None, max_length=20000)
    gold_evidence: list[PromoteEvidenceInput] | None = Field(default=None, max_length=50)
    category: str | None = Field(default=None, max_length=100)
    split: Literal["train", "valid", "test"] = "test"

    @field_validator("category")
    @classmethod
    def _strip_category(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class PromoteTraceDatasetItemResponse(BaseSchema):
    dataset_id: uuid.UUID
    version_id: uuid.UUID
    version: int
    item_id: uuid.UUID
    item_key: str
    created: bool
    created_draft_version: bool
    item_count: int


__all__ = [
    "AgentSpanRead",
    "AgentStatsBucket",
    "LatencyScope",
    "ObservabilityOverviewRead",
    "PromoteEvidenceInput",
    "PromoteTraceDatasetItemRequest",
    "PromoteTraceDatasetItemResponse",
    "SpanKind",
    "SpanStatus",
    "TimeSeriesPoint",
    "TraceDetailRead",
    "TraceListItem",
]
