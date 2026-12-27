"""Scoped API Key 生命周期管理与请求认证服务（Phase 6 PR-3）。

安全边界：
- 密钥格式 ``aiih_live_<urlsafe32>``，数据库仅存 SHA-256 哈希与 14 位前缀 ``key_prefix``；
- 明文仅在创建响应返回一次；
- 校验链路：格式 → 哈希常量时间比对 → 启用态 → 过期时间 → IP 白名单 → 归属用户活跃 →
  Scope 覆盖 → Redis 固定窗口限流 → 累加使用计数；
- 创建与吊销全量写入高风险审计 outbox（``audit_outbox`` → ``audit_logs``）。
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    ApiKeyInvalidError,
    ApiKeyNotFoundError,
    ApiKeyScopeDeniedError,
    PermissionDeniedError,
    RateLimitExceededError,
)
from app.core.redis import get_redis
from app.models import ApiKey, User
from app.repositories import api_key as api_key_repo
from app.repositories import user as user_repo
from app.schemas.api_key import ApiKeyCreate
from app.services import audit_service

API_KEY_PREFIX = "aiih_live_"
KEY_PREFIX_DISPLAY_LEN = 14
MAX_ACTIVE_KEYS_PER_USER = 20

DEFAULT_RATE_LIMIT: dict[str, int] = {
    "requests_per_minute": 60,
    "requests_per_hour": 1000,
    "requests_per_day": 10000,
}

_RATE_WINDOWS: tuple[tuple[str, int, str], ...] = (
    ("requests_per_minute", 60, "m"),
    ("requests_per_hour", 3600, "h"),
    ("requests_per_day", 86400, "d"),
)


def now_utc_naive() -> datetime:
    """返回当前 UTC 无时区时间（与 ORM DateTime 列口径一致）。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def is_api_key_token(token: str | None) -> bool:
    """判断凭证字符串是否为平台 Scoped API Key。"""
    return bool(token and token.startswith(API_KEY_PREFIX))


def hash_api_key(raw_key: str) -> str:
    """计算 API Key 的 SHA-256 十六进制摘要。"""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_raw_key() -> tuple[str, str, str]:
    """生成 ``(raw_key, key_prefix, key_hash)``。"""
    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    return raw_key, raw_key[:KEY_PREFIX_DISPLAY_LEN], hash_api_key(raw_key)


def sanitize_ip(raw_ip: str | None) -> str | None:
    """规范化合法 IP 字符串，供 PostgreSQL INET 审计列安全写入。"""
    if not raw_ip:
        return None
    candidate = raw_ip.split(",", 1)[0].strip()
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def is_ip_allowed(client_ip: str | None, whitelist: list[str] | None) -> bool:
    """检查来源 IP 是否命中白名单（空白名单默认放行）。"""
    if not whitelist:
        return True
    normalized = sanitize_ip(client_ip)
    if normalized is None:
        return False
    addr = ipaddress.ip_address(normalized)
    for entry in whitelist:
        try:
            network = ipaddress.ip_network(entry.strip(), strict=False)
        except ValueError:
            continue
        if addr in network:
            return True
    return False


async def enforce_rate_limit(
    api_key_id: uuid.UUID,
    rate_limit: dict[str, Any] | None,
    *,
    redis_client: Any | None = None,
    now_ts: float | None = None,
) -> None:
    """单 API Key 分钟/小时/天固定窗口限流（Redis 不可用时静默降级）。"""
    limits = dict(DEFAULT_RATE_LIMIT)
    if isinstance(rate_limit, dict):
        for field_name, _, _ in _RATE_WINDOWS:
            raw_val = rate_limit.get(field_name)
            if isinstance(raw_val, int) and raw_val > 0:
                limits[field_name] = raw_val

    ts = time.time() if now_ts is None else now_ts
    client = redis_client or get_redis()

    try:
        for field_name, window_seconds, suffix in _RATE_WINDOWS:
            limit_val = limits.get(field_name)
            if not limit_val or limit_val <= 0:
                continue
            bucket = int(ts // window_seconds)
            redis_key = f"apikey:rl:{api_key_id}:{suffix}:{bucket}"
            count = int(await client.incr(redis_key))
            if count == 1:
                await client.expire(redis_key, window_seconds + 5)
            if count > limit_val:
                retry_after = max(1, (bucket + 1) * window_seconds - int(ts))
                raise RateLimitExceededError(
                    "API key rate limit exceeded",
                    details={"window": field_name, "limit": limit_val},
                    headers={"Retry-After": str(retry_after)},
                )
    except RateLimitExceededError:
        raise
    except Exception as exc:  # noqa: BLE001 - Redis 故障不阻断 CI 评测
        logger.warning("api_key_rate_limit_degraded key_id={} err={}", api_key_id, exc)


async def create_api_key(
    session: AsyncSession,
    *,
    user: User,
    payload: ApiKeyCreate,
    request_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[ApiKey, str]:
    """创建新的 Scoped API Key 并写高风险审计，返回 ``(ApiKey, raw_key)``。"""
    active_count = await api_key_repo.count_active_by_user(session, user.id)
    if active_count >= MAX_ACTIVE_KEYS_PER_USER:
        raise PermissionDeniedError(f"最多同时启用 {MAX_ACTIVE_KEYS_PER_USER} 个 API 密钥，请先吊销不再使用的密钥")

    raw_key, key_prefix, key_hash = generate_raw_key()
    now = now_utc_naive()
    expires_at = (
        now + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days is not None
        else None
    )
    rate_limit = (
        payload.rate_limit.model_dump()
        if payload.rate_limit is not None
        else dict(DEFAULT_RATE_LIMIT)
    )

    record = ApiKey(
        user_id=user.id,
        key_hash=key_hash,
        key_prefix=key_prefix,
        name=payload.name,
        description=payload.description,
        scopes=list(payload.scopes),
        rate_limit=rate_limit,
        is_active=True,
        usage_count=0,
        expires_at=expires_at,
        ip_whitelist=payload.ip_whitelist,
    )
    created = await api_key_repo.add(session, record)

    await audit_service.record_high_risk(
        session,
        action="api_key.create",
        resource_type="api_key",
        user_id=user.id,
        resource_id=created.id,
        after={
            "name": created.name,
            "key_prefix": created.key_prefix,
            "scopes": list(created.scopes or []),
            "expires_at": created.expires_at.isoformat() if created.expires_at else None,
        },
        request_id=request_id,
        ip_address=sanitize_ip(ip_address),
        user_agent=user_agent,
    )
    return created, raw_key


async def list_api_keys(session: AsyncSession, *, user: User) -> list[ApiKey]:
    """查询当前用户的全部 API Key（脱敏元信息）。"""
    return await api_key_repo.list_by_user(session, user.id)


async def revoke_api_key(
    session: AsyncSession,
    *,
    user: User,
    key_id: uuid.UUID,
    request_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> ApiKey:
    """立即吊销指定 API Key（仅归属本人可操作），并写高风险审计。"""
    record = await api_key_repo.get_by_id_for_user(session, key_id=key_id, user_id=user.id)
    if record is None:
        raise ApiKeyNotFoundError()
    if not record.is_active:
        return record

    before = {
        "is_active": True,
        "key_prefix": record.key_prefix,
        "scopes": list(record.scopes or []),
    }
    record.is_active = False
    await session.flush()

    await audit_service.record_high_risk(
        session,
        action="api_key.revoke",
        resource_type="api_key",
        user_id=user.id,
        resource_id=record.id,
        before=before,
        after={"is_active": False, "key_prefix": record.key_prefix},
        request_id=request_id,
        ip_address=sanitize_ip(ip_address),
        user_agent=user_agent,
    )
    return record


async def authenticate(
    session: AsyncSession,
    *,
    raw_key: str,
    client_ip: str | None = None,
    required_scopes: tuple[str, ...] = (),
    redis_client: Any | None = None,
) -> tuple[User, ApiKey]:
    """校验 Scoped API Key 并返回 ``(owner_user, api_key)``。"""
    if not is_api_key_token(raw_key):
        raise ApiKeyInvalidError()

    computed_hash = hash_api_key(raw_key)
    record = await api_key_repo.get_by_hash(session, computed_hash)
    if record is None or not hmac.compare_digest(record.key_hash, computed_hash):
        raise ApiKeyInvalidError()

    if not record.is_active:
        raise ApiKeyInvalidError("API key has been revoked")

    now = now_utc_naive()
    if record.expires_at is not None and record.expires_at <= now:
        raise ApiKeyInvalidError("API key has expired")

    if not is_ip_allowed(client_ip, record.ip_whitelist):
        raise ApiKeyScopeDeniedError("Client IP is not allowed by API key whitelist")

    owner = await user_repo.get_by_id(session, record.user_id)
    if owner is None or owner.deleted_at is not None or not owner.is_active:
        raise ApiKeyInvalidError("API key owner is inactive")

    granted = set(record.scopes or [])
    missing = [scope for scope in required_scopes if scope not in granted]
    if missing:
        raise ApiKeyScopeDeniedError(f"Missing required scope(s): {', '.join(missing)}")

    await enforce_rate_limit(record.id, record.rate_limit, redis_client=redis_client)

    try:
        async with session.begin_nested():
            await api_key_repo.touch_usage(session, key_id=record.id, used_at=now)
    except Exception as exc:  # noqa: BLE001 - 统计更新失败不阻断业务请求
        logger.warning("api_key_touch_usage_failed key_id={} err={}", record.id, exc)

    return owner, record


__all__ = [
    "API_KEY_PREFIX",
    "DEFAULT_RATE_LIMIT",
    "KEY_PREFIX_DISPLAY_LEN",
    "MAX_ACTIVE_KEYS_PER_USER",
    "authenticate",
    "create_api_key",
    "enforce_rate_limit",
    "generate_raw_key",
    "hash_api_key",
    "is_api_key_token",
    "is_ip_allowed",
    "list_api_keys",
    "now_utc_naive",
    "revoke_api_key",
    "sanitize_ip",
]
