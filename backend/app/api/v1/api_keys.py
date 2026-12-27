"""Scoped API Key 管理路由（Phase 6 PR-3）。

安全约束：
- 本路由全部端点**仅允许 JWT 认证**（``require_roles("admin", "user")``），
  禁止使用 API Key 签发、列举或吊销 API Key；
- ``POST /api/v1/api-keys`` 一次性返回明文 ``raw_key``，后续仅展示 ``key_prefix``；
- 创建与吊销自动落 ``audit_outbox`` 高风险审计。
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.database import get_db
from app.models import ApiKey, User
from app.schemas.api_key import (
    ApiKeyCreate,
    ApiKeyCreateResponse,
    ApiKeyListResponse,
    ApiKeyRead,
)
from app.services import api_key_service as service

router = APIRouter()

MANAGE_ROLES = ("admin", "user")


def _extract_request_meta(request: Request) -> tuple[str | None, str | None, str | None]:
    request_id = getattr(request.state, "request_id", None) or request.headers.get("X-Request-ID")
    forwarded = request.headers.get("X-Forwarded-For") or request.headers.get("X-Real-IP")
    client_ip = forwarded or (request.client.host if request.client else None)
    user_agent = request.headers.get("User-Agent")
    return request_id, client_ip, user_agent


def _to_read(row: ApiKey) -> ApiKeyRead:
    return ApiKeyRead(
        id=row.id,
        name=row.name,
        description=row.description,
        key_prefix=row.key_prefix,
        scopes=list(row.scopes or []),
        rate_limit=dict(row.rate_limit or {}),
        is_active=bool(row.is_active),
        last_used_at=row.last_used_at,
        usage_count=int(row.usage_count or 0),
        created_at=row.created_at,
        expires_at=row.expires_at,
        ip_whitelist=list(row.ip_whitelist) if row.ip_whitelist else None,
    )


@router.post(
    "",
    response_model=ApiKeyCreateResponse,
    response_model_by_alias=False,
    status_code=status.HTTP_201_CREATED,
    summary="创建 Scoped API Key（仅此一次返回明文 raw_key）",
)
async def create_api_key(
    payload: ApiKeyCreate,
    request: Request,
    user: User = Depends(require_roles(*MANAGE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> ApiKeyCreateResponse:
    request_id, client_ip, user_agent = _extract_request_meta(request)
    record, raw_key = await service.create_api_key(
        session,
        user=user,
        payload=payload,
        request_id=request_id,
        ip_address=client_ip,
        user_agent=user_agent,
    )
    base = _to_read(record)
    return ApiKeyCreateResponse(**base.model_dump(), raw_key=raw_key)


@router.get(
    "",
    response_model=ApiKeyListResponse,
    response_model_by_alias=False,
    summary="查询当前用户的 API Key 列表（脱敏）",
)
async def list_api_keys(
    user: User = Depends(require_roles(*MANAGE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> ApiKeyListResponse:
    rows = await service.list_api_keys(session, user=user)
    return ApiKeyListResponse(items=[_to_read(row) for row in rows])


@router.delete(
    "/{key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="立即吊销指定 API Key",
)
async def revoke_api_key(
    key_id: uuid.UUID,
    request: Request,
    user: User = Depends(require_roles(*MANAGE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> Response:
    request_id, client_ip, user_agent = _extract_request_meta(request)
    await service.revoke_api_key(
        session,
        user=user,
        key_id=key_id,
        request_id=request_id,
        ip_address=client_ip,
        user_agent=user_agent,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
