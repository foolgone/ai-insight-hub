"""API 依赖：当前用户、Scoped API Key 认证、RBAC、BYOK 守门。

- ``get_token_payload``：仅接受 JWT ``Authorization: Bearer <access>``，明确拒绝 API Key；
- ``get_current_user``：加载当前登录用户（JWT-only）；
- ``require_roles``：角色白名单（admin / user / viewer，JWT-only）；
- ``get_auth_context`` / ``require_scopes``：支持 JWT 或 Scoped API Key
  （``Authorization: Bearer aiih_live_...`` / ``X-API-Key: aiih_live_...``）。
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from fastapi import Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import (
    ApiKeyScopeDeniedError,
    LLMCredentialInvalidError,
    LLMCredentialNotConfiguredError,
    PermissionDeniedError,
    TokenExpiredError,
    UserNotFoundError,
)
from app.core.pagination import PaginationParams
from app.core.redis import is_token_blacklisted
from app.core.security import decode_token
from app.models import ApiKey, User
from app.repositories import user as user_repo
from app.services import api_key_service
from app.services.credential_service import credential_service


@dataclass(frozen=True)
class AuthContext:
    """统一请求认证上下文（区分 JWT 用户会话与 Scoped API Key）。"""

    user: User
    auth_type: Literal["jwt", "api_key"]
    api_key: ApiKey | None = None
    scopes: frozenset[str] = frozenset()


def _extract_api_key_header(
    authorization: str | None,
    x_api_key: str | None,
) -> str | None:
    """从 ``X-API-Key`` 或 ``Authorization: Bearer aiih_live_...`` 提取 API Key。"""
    if x_api_key and x_api_key.strip():
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        if api_key_service.is_api_key_token(token):
            return token
    return None


def _extract_client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("X-Forwarded-For") or request.headers.get("X-Real-IP")
    if forwarded:
        return forwarded
    return request.client.host if request.client else None


async def get_token_payload(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> dict:
    """解析并校验 JWT access token（JWT-only 路由；携带 API Key 返回 403）。"""
    if _extract_api_key_header(authorization, x_api_key) is not None:
        raise ApiKeyScopeDeniedError(
            "API key cannot access this endpoint; JWT authentication is required"
        )
    if not authorization or not authorization.lower().startswith("bearer "):
        raise TokenExpiredError("Missing access token")
    token = authorization.split(" ", 1)[1].strip()
    payload = decode_token(token, "access")
    if await is_token_blacklisted(str(payload["jti"])):
        raise TokenExpiredError("Access token revoked")
    return payload


async def _load_jwt_user(session: AsyncSession, payload: dict) -> User:
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:  # pragma: no cover - 已由 decode_token 保证
        raise TokenExpiredError("Invalid token subject") from exc

    user = await user_repo.get_by_id(session, user_id)
    if user is None or user.deleted_at is not None:
        raise UserNotFoundError()
    if not user.is_active:
        raise PermissionDeniedError("User is inactive")
    return user


async def get_current_user(
    payload: dict = Depends(get_token_payload),
    session: AsyncSession = Depends(get_db),
) -> User:
    """当前登录用户（JWT-only）。"""
    return await _load_jwt_user(session, payload)


async def get_auth_context(
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    session: AsyncSession = Depends(get_db),
) -> AuthContext:
    """同时支持 JWT 与 Scoped API Key 的认证上下文依赖。"""
    raw_key = _extract_api_key_header(authorization, x_api_key)
    if raw_key is not None:
        user, record = await api_key_service.authenticate(
            session,
            raw_key=raw_key,
            client_ip=_extract_client_ip(request),
        )
        return AuthContext(
            user=user,
            auth_type="api_key",
            api_key=record,
            scopes=frozenset(record.scopes or ()),
        )
    payload = await get_token_payload(authorization=authorization, x_api_key=None)
    user = await _load_jwt_user(session, payload)
    return AuthContext(user=user, auth_type="jwt")


def require_roles(*roles: str) -> Callable:
    """生成角色校验依赖（JWT-only）；角色不足 → 403 AUTH_FORBIDDEN。"""

    async def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise PermissionDeniedError("Insufficient role")
        return user

    return dependency


def require_scopes(
    *scopes: str,
    roles: tuple[str, ...] = ("admin", "user", "viewer"),
) -> Callable:
    """生成双通道认证依赖：JWT 校验角色；Scoped API Key 同时校验 scope 与归属用户角色。"""

    async def dependency(
        request: Request,
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        session: AsyncSession = Depends(get_db),
    ) -> User:
        raw_key = _extract_api_key_header(authorization, x_api_key)
        if raw_key is not None:
            user, _record = await api_key_service.authenticate(
                session,
                raw_key=raw_key,
                client_ip=_extract_client_ip(request),
                required_scopes=scopes,
            )
            if user.role not in roles:
                raise PermissionDeniedError("Insufficient role")
            return user

        payload = await get_token_payload(authorization=authorization, x_api_key=None)
        user = await _load_jwt_user(session, payload)
        if user.role not in roles:
            raise PermissionDeniedError("Insufficient role")
        return user

    return dependency


async def require_llm_credential(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> User:
    """BYOK 守门（AI 触发端点专用）。

    - ``ALLOW_SERVER_KEY_FALLBACK=true``（开发/CI）→ 放行，行为与现状一致；
    - 无凭据 → 428 ``LLM_CREDENTIAL_NOT_CONFIGURED``（不入队、不发 LLM）；
    - 凭据已标记 invalid → 400 ``LLM_CREDENTIAL_INVALID``（引导更新）。
    """
    if not settings.BYOK_ENABLED or settings.ALLOW_SERVER_KEY_FALLBACK:
        return user
    credential = await credential_service.get_credential(session, user.id)
    if credential is None:
        raise LLMCredentialNotConfiguredError()
    if credential.status != "active":
        raise LLMCredentialInvalidError()
    return user


async def pagination_params(
    page: int = Query(1, ge=1, description="页码（从 1 开始）"),
    limit: int = Query(20, ge=1, le=100, description="每页条数（默认 20，最大 100）"),
    sort: str | None = Query(None, description="排序字段，前缀 - 表示降序（如 -created_at）"),
) -> PaginationParams:
    """分页查询参数依赖（HTTP 侧校验，service/仓储只接收中立对象）。"""
    return PaginationParams(page=page, limit=limit, sort=sort)


__all__ = [
    "AuthContext",
    "get_auth_context",
    "get_current_user",
    "get_token_payload",
    "pagination_params",
    "require_llm_credential",
    "require_roles",
    "require_scopes",
]
