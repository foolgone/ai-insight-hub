"""Scoped API Key 请求/响应 DTO（Phase 6 PR-3）。"""
from __future__ import annotations

import ipaddress
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from app.schemas.base import BaseSchema

ApiKeyScope = Literal["rag:read", "rag:eval", "dataset:read", "obs:read"]

VALID_API_KEY_SCOPES: tuple[str, ...] = (
    "rag:read",
    "rag:eval",
    "dataset:read",
    "obs:read",
)


class ApiKeyRateLimit(BaseSchema):
    """单 Key 速率限制配置。"""

    requests_per_minute: int = Field(default=60, ge=1, le=600)
    requests_per_hour: int = Field(default=1000, ge=1, le=20000)
    requests_per_day: int = Field(default=10000, ge=1, le=200000)


class ApiKeyCreate(BaseSchema):
    """创建 Scoped API Key 请求。"""

    name: str = Field(..., min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    scopes: list[ApiKeyScope] = Field(..., min_length=1)
    expires_in_days: int | None = Field(default=90, ge=1, le=365)
    ip_whitelist: list[str] | None = Field(default=None, max_length=20)
    rate_limit: ApiKeyRateLimit | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name must not be blank")
        return cleaned

    @field_validator("description")
    @classmethod
    def _strip_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("scopes")
    @classmethod
    def _dedupe_scopes(cls, value: list[ApiKeyScope]) -> list[ApiKeyScope]:
        seen: list[ApiKeyScope] = []
        for scope in value:
            if scope not in seen:
                seen.append(scope)
        return seen

    @field_validator("ip_whitelist")
    @classmethod
    def _validate_ip_whitelist(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        normalized: list[str] = []
        for raw in value:
            entry = raw.strip()
            if not entry:
                continue
            try:
                ipaddress.ip_network(entry, strict=False)
            except ValueError as exc:
                raise ValueError(f"Invalid IP or CIDR entry: {entry}") from exc
            if entry not in normalized:
                normalized.append(entry)
        return normalized or None


class ApiKeyRead(BaseSchema):
    """API Key 元信息（永不返回 key_hash 或明文）。"""

    id: uuid.UUID
    name: str
    description: str | None = None
    key_prefix: str
    scopes: list[str] = Field(default_factory=list)
    rate_limit: dict[str, Any] = Field(default_factory=dict)
    is_active: bool
    last_used_at: datetime | None = None
    usage_count: int = 0
    created_at: datetime | None = None
    expires_at: datetime | None = None
    ip_whitelist: list[str] | None = None


class ApiKeyCreateResponse(ApiKeyRead):
    """创建响应：一次性返回完整明文 raw_key，后续无法再查回。"""

    raw_key: str


class ApiKeyListResponse(BaseSchema):
    """API Key 列表响应。"""

    items: list[ApiKeyRead]


__all__ = [
    "ApiKeyCreate",
    "ApiKeyCreateResponse",
    "ApiKeyListResponse",
    "ApiKeyRateLimit",
    "ApiKeyRead",
    "ApiKeyScope",
    "VALID_API_KEY_SCOPES",
]
