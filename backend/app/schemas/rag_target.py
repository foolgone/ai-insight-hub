"""第三方 RAG 被测目标 Schemas（Phase 4 1A）。"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from app.schemas.base import BaseSchema

TargetEnvTag = Literal["dev", "staging", "production"]
TargetPresetType = Literal["custom", "dify", "fastgpt", "weknora", "openai_compatible"]
TargetHttpMethod = Literal["POST", "GET"]
TargetResponseFormat = Literal["json", "sse"]
TargetCapability = Literal["unknown", "blackbox", "graybox"]


class HeaderPreviewItem(BaseSchema):
    key: str
    masked: str


class RagTargetPreset(BaseSchema):
    preset_type: TargetPresetType
    label: str
    description: str
    http_method: TargetHttpMethod
    request_template: dict[str, Any]
    response_format: TargetResponseFormat
    answer_path: str
    contexts_path: str | None = None
    context_field_map: dict[str, str] = Field(default_factory=dict)
    sse_event_filter: str | None = None
    header_hints: list[str] = Field(default_factory=list)


class RagTargetCreate(BaseSchema):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    env_tag: TargetEnvTag = "staging"
    preset_type: TargetPresetType = "custom"
    endpoint_url: str = Field(min_length=8, max_length=500)
    http_method: TargetHttpMethod = "POST"
    headers: dict[str, str] = Field(default_factory=dict)
    request_template: dict[str, Any] = Field(default_factory=lambda: {"query": "{{query}}"})
    response_format: TargetResponseFormat = "json"
    answer_path: str = Field(min_length=1, max_length=200, default="answer")
    contexts_path: str | None = Field(default=None, max_length=200)
    context_field_map: dict[str, str] = Field(default_factory=dict)
    sse_event_filter: str | None = Field(default=None, max_length=64)
    timeout_seconds: float = Field(default=30.0, ge=1.0, le=180.0)
    max_retries: int = Field(default=1, ge=0, le=3)

    @field_validator("name", "endpoint_url", "answer_path")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("字段不能为空")
        return cleaned

    @field_validator("contexts_path", "sse_event_filter", "description")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class RagTargetUpdate(BaseSchema):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    env_tag: TargetEnvTag | None = None
    preset_type: TargetPresetType | None = None
    endpoint_url: str | None = Field(default=None, min_length=8, max_length=500)
    http_method: TargetHttpMethod | None = None
    # None 表示保留原有加密 Header；{} 表示清空；非空 dict 表示替换
    headers: dict[str, str] | None = None
    request_template: dict[str, Any] | None = None
    response_format: TargetResponseFormat | None = None
    answer_path: str | None = Field(default=None, min_length=1, max_length=200)
    contexts_path: str | None = Field(default=None, max_length=200)
    context_field_map: dict[str, str] | None = None
    sse_event_filter: str | None = Field(default=None, max_length=64)
    timeout_seconds: float | None = Field(default=None, ge=1.0, le=180.0)
    max_retries: int | None = Field(default=None, ge=0, le=3)


class RagTargetRead(BaseSchema):
    id: uuid.UUID
    name: str
    description: str | None = None
    env_tag: TargetEnvTag
    preset_type: TargetPresetType
    endpoint_url: str
    http_method: TargetHttpMethod
    header_keys_preview: list[HeaderPreviewItem] = Field(default_factory=list)
    request_template: dict[str, Any] = Field(default_factory=dict)
    response_format: TargetResponseFormat
    answer_path: str
    contexts_path: str | None = None
    context_field_map: dict[str, Any] = Field(default_factory=dict)
    sse_event_filter: str | None = None
    timeout_seconds: float
    max_retries: int
    detected_capability: TargetCapability
    last_tested_at: datetime | None = None
    last_test_status: str | None = None
    last_test_error: str | None = None
    created_at: datetime
    updated_at: datetime


class RagTargetListItem(BaseSchema):
    id: uuid.UUID
    name: str
    description: str | None = None
    env_tag: TargetEnvTag
    preset_type: TargetPresetType
    endpoint_url: str
    response_format: TargetResponseFormat
    detected_capability: TargetCapability
    last_tested_at: datetime | None = None
    last_test_status: str | None = None
    created_at: datetime


class RagTargetTestDraftRequest(BaseSchema):
    endpoint_url: str = Field(min_length=8, max_length=500)
    http_method: TargetHttpMethod = "POST"
    headers: dict[str, str] = Field(default_factory=dict)
    request_template: dict[str, Any] = Field(default_factory=lambda: {"query": "{{query}}"})
    response_format: TargetResponseFormat = "json"
    answer_path: str = Field(min_length=1, max_length=200, default="answer")
    contexts_path: str | None = Field(default=None, max_length=200)
    context_field_map: dict[str, str] = Field(default_factory=dict)
    sse_event_filter: str | None = Field(default=None, max_length=64)
    timeout_seconds: float = Field(default=30.0, ge=1.0, le=180.0)
    query: str = Field(min_length=1, max_length=2000, default="你好，请问退货政策是什么？")
    top_k: int = Field(default=5, ge=1, le=50)


class RagTargetTestRequest(BaseSchema):
    query: str = Field(min_length=1, max_length=2000, default="你好，请问退货政策是什么？")
    top_k: int = Field(default=5, ge=1, le=50)


class RagTargetTestResponse(BaseSchema):
    ok: bool
    detected_capability: TargetCapability
    latency_ms: int
    http_status: int | None = None
    answer: str | None = None
    contexts: list[dict[str, Any]] = Field(default_factory=list)
    context_count: int = 0
    raw_preview: Any = None
    error_message: str | None = None


__all__ = [
    "HeaderPreviewItem",
    "RagTargetCreate",
    "RagTargetListItem",
    "RagTargetPreset",
    "RagTargetRead",
    "RagTargetTestDraftRequest",
    "RagTargetTestRequest",
    "RagTargetTestResponse",
    "RagTargetUpdate",
    "TargetCapability",
    "TargetEnvTag",
    "TargetHttpMethod",
    "TargetPresetType",
    "TargetResponseFormat",
]
