"""Scoped API Key 单元测试（Phase 6 PR-3，无外部数据库依赖）。"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.core.exceptions import (
    ApiKeyInvalidError,
    ApiKeyNotFoundError,
    ApiKeyScopeDeniedError,
    PermissionDeniedError,
    RateLimitExceededError,
)
from app.schemas.api_key import ApiKeyCreate
from app.services import api_key_service

pytestmark = pytest.mark.unit


class _FakeRedis:
    def __init__(self, *, fail: bool = False) -> None:
        self.counts: dict[str, int] = {}
        self.ttls: dict[str, int] = {}
        self.fail = fail

    async def incr(self, key: str) -> int:
        if self.fail:
            raise ConnectionError("redis down")
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    async def expire(self, key: str, ttl: int) -> None:
        if self.fail:
            raise ConnectionError("redis down")
        self.ttls[key] = ttl


class _DummyNested:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args) -> bool:
        return False


class _FakeSession:
    def begin_nested(self) -> _DummyNested:
        return _DummyNested()

    async def flush(self) -> None:
        return None


def test_generate_and_hash_raw_key() -> None:
    raw_key, key_prefix, key_hash = api_key_service.generate_raw_key()
    assert raw_key.startswith(api_key_service.API_KEY_PREFIX)
    assert api_key_service.is_api_key_token(raw_key) is True
    assert api_key_service.is_api_key_token("eyJhbGciOiJIUzI1NiJ9.x.y") is False
    assert key_prefix == raw_key[:14]
    assert len(key_prefix) == 14
    assert key_hash == api_key_service.hash_api_key(raw_key)
    assert len(key_hash) == 64


def test_schema_validation_and_dedupe() -> None:
    payload = ApiKeyCreate(
        name="  GitHub Actions Gate  ",
        description="  CI regression runner  ",
        scopes=["rag:read", "rag:eval", "rag:read"],
        expires_in_days=30,
        ip_whitelist=["10.0.0.1", " 192.168.1.0/24 ", "10.0.0.1", ""],
    )
    assert payload.name == "GitHub Actions Gate"
    assert payload.description == "CI regression runner"
    assert payload.scopes == ["rag:read", "rag:eval"]
    assert payload.ip_whitelist == ["10.0.0.1", "192.168.1.0/24"]

    with pytest.raises(ValidationError):
        ApiKeyCreate(name="   ", scopes=["rag:read"])

    with pytest.raises(ValidationError):
        ApiKeyCreate(name="bad-scope", scopes=["admin:all"])  # type: ignore[list-item]

    with pytest.raises(ValidationError):
        ApiKeyCreate(name="bad-ip", scopes=["rag:read"], ip_whitelist=["not-an-ip"])


def test_ip_whitelist_matching() -> None:
    assert api_key_service.is_ip_allowed(None, None) is True
    assert api_key_service.is_ip_allowed("1.2.3.4", []) is True
    assert api_key_service.is_ip_allowed("10.0.1.5", ["10.0.1.0/24"]) is True
    assert api_key_service.is_ip_allowed("10.0.1.5, 172.16.0.1", ["10.0.1.0/24"]) is True
    assert api_key_service.is_ip_allowed("10.0.2.5", ["10.0.1.0/24"]) is False
    assert api_key_service.is_ip_allowed("testclient", ["10.0.1.0/24"]) is False
    assert api_key_service.is_ip_allowed(None, ["10.0.1.0/24"]) is False


@pytest.mark.asyncio
async def test_enforce_rate_limit_blocks_and_degrades() -> None:
    key_id = uuid.uuid4()
    fake_redis = _FakeRedis()
    limits = {"requests_per_minute": 2, "requests_per_hour": 100, "requests_per_day": 1000}

    await api_key_service.enforce_rate_limit(key_id, limits, redis_client=fake_redis, now_ts=120.0)
    await api_key_service.enforce_rate_limit(key_id, limits, redis_client=fake_redis, now_ts=125.0)
    with pytest.raises(RateLimitExceededError) as exc_info:
        await api_key_service.enforce_rate_limit(
            key_id, limits, redis_client=fake_redis, now_ts=130.0
        )
    assert exc_info.value.headers is not None
    assert int(exc_info.value.headers["Retry-After"]) >= 1

    # Redis 异常时静默降级不阻塞
    broken_redis = _FakeRedis(fail=True)
    await api_key_service.enforce_rate_limit(key_id, limits, redis_client=broken_redis)


@pytest.mark.asyncio
async def test_authenticate_checks_lifecycle_scopes_ip_and_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw_key, key_prefix, key_hash = api_key_service.generate_raw_key()
    owner_id = uuid.uuid4()
    key_id = uuid.uuid4()
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    def _make_record(**overrides):
        base = {
            "id": key_id,
            "user_id": owner_id,
            "key_hash": key_hash,
            "key_prefix": key_prefix,
            "scopes": ["rag:read"],
            "rate_limit": {"requests_per_minute": 10},
            "is_active": True,
            "expires_at": now + timedelta(days=7),
            "ip_whitelist": ["10.10.0.0/16"],
        }
        base.update(overrides)
        return SimpleNamespace(**base)

    owner = SimpleNamespace(id=owner_id, role="user", is_active=True, deleted_at=None)
    touch_mock = AsyncMock()
    monkeypatch.setattr(api_key_service.api_key_repo, "touch_usage", touch_mock)
    monkeypatch.setattr(api_key_service.user_repo, "get_by_id", AsyncMock(return_value=owner))

    session = _FakeSession()
    redis = _FakeRedis()

    # 1. 非法前缀
    with pytest.raises(ApiKeyInvalidError):
        await api_key_service.authenticate(
            session,  # type: ignore[arg-type]
            raw_key="bad_token",
            redis_client=redis,
        )

    # 2. 已吊销
    monkeypatch.setattr(
        api_key_service.api_key_repo,
        "get_by_hash",
        AsyncMock(return_value=_make_record(is_active=False)),
    )
    with pytest.raises(ApiKeyInvalidError):
        await api_key_service.authenticate(
            session,  # type: ignore[arg-type]
            raw_key=raw_key,
            client_ip="10.10.1.2",
            redis_client=redis,
        )

    # 3. 已过期
    monkeypatch.setattr(
        api_key_service.api_key_repo,
        "get_by_hash",
        AsyncMock(return_value=_make_record(expires_at=now - timedelta(seconds=1))),
    )
    with pytest.raises(ApiKeyInvalidError):
        await api_key_service.authenticate(
            session,  # type: ignore[arg-type]
            raw_key=raw_key,
            client_ip="10.10.1.2",
            redis_client=redis,
        )

    # 4. IP 不在白名单
    monkeypatch.setattr(
        api_key_service.api_key_repo,
        "get_by_hash",
        AsyncMock(return_value=_make_record()),
    )
    with pytest.raises(ApiKeyScopeDeniedError):
        await api_key_service.authenticate(
            session,  # type: ignore[arg-type]
            raw_key=raw_key,
            client_ip="192.168.1.9",
            redis_client=redis,
        )

    # 5. Scope 不足
    with pytest.raises(ApiKeyScopeDeniedError):
        await api_key_service.authenticate(
            session,  # type: ignore[arg-type]
            raw_key=raw_key,
            client_ip="10.10.1.2",
            required_scopes=("rag:eval",),
            redis_client=redis,
        )

    # 6. 校验通过并累加 usage
    user_out, key_out = await api_key_service.authenticate(
        session,  # type: ignore[arg-type]
        raw_key=raw_key,
        client_ip="10.10.1.2",
        required_scopes=("rag:read",),
        redis_client=redis,
    )
    assert user_out.id == owner_id
    assert key_out.id == key_id
    touch_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_create_quota_and_revoke_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    user = SimpleNamespace(id=uuid.uuid4(), role="user")
    session = _FakeSession()

    monkeypatch.setattr(
        api_key_service.api_key_repo,
        "count_active_by_user",
        AsyncMock(return_value=api_key_service.MAX_ACTIVE_KEYS_PER_USER),
    )
    with pytest.raises(PermissionDeniedError):
        await api_key_service.create_api_key(
            session,  # type: ignore[arg-type]
            user=user,  # type: ignore[arg-type]
            payload=ApiKeyCreate(name="over-limit", scopes=["rag:read"]),
        )

    monkeypatch.setattr(
        api_key_service.api_key_repo,
        "get_by_id_for_user",
        AsyncMock(return_value=None),
    )
    with pytest.raises(ApiKeyNotFoundError):
        await api_key_service.revoke_api_key(
            session,  # type: ignore[arg-type]
            user=user,  # type: ignore[arg-type]
            key_id=uuid.uuid4(),
        )
