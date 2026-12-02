"""Phase 2-C 安全细节加固单元测试：Refresh Token 原子轮换防 TOCTOU + 异步 DNS 解析。"""
from __future__ import annotations

import asyncio
import threading
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.core import redis as redis_mod
from app.core.exceptions import RefreshTokenInvalidError
from app.core.security import create_refresh_token
from app.core.url_guard import UnsafeUrlError, assert_safe_base_url_async
from app.services import auth_service


class _FakeAtomicRedis:
    """模拟 Redis SET NX EX 原子语义。"""

    def __init__(self) -> None:
        self._store: dict[str, tuple[str, int | None]] = {}

    async def set(
        self, key: str, value: str, *, nx: bool = False, ex: int | None = None
    ) -> bool | None:
        if nx and key in self._store:
            return None
        self._store[key] = (value, ex)
        return True


@pytest.mark.asyncio
async def test_consume_token_once_is_atomic_and_rejects_expired() -> None:
    fake = _FakeAtomicRedis()
    with patch.object(redis_mod, "get_redis", return_value=fake):
        assert await redis_mod.consume_token_once("jti-expired", 0) is False
        assert await redis_mod.consume_token_once("jti-1", 60) is True
        assert await redis_mod.consume_token_once("jti-1", 60) is False


@pytest.mark.asyncio
async def test_refresh_concurrent_replay_only_allows_single_winner() -> None:
    fake = _FakeAtomicRedis()
    user_id = uuid.uuid4()
    tenant_id = uuid.uuid4()
    user = SimpleNamespace(
        id=user_id,
        tenant_id=tenant_id,
        role="user",
        is_active=True,
        deleted_at=None,
    )
    refresh_token, _, _ = create_refresh_token(str(user_id), "user", tenant_id=str(tenant_id))

    session = SimpleNamespace(get=AsyncMock(return_value=user))

    with patch.object(redis_mod, "get_redis", return_value=fake):
        results = await asyncio.gather(
            auth_service.refresh(session, refresh_token=refresh_token),
            auth_service.refresh(session, refresh_token=refresh_token),
            return_exceptions=True,
        )

    successes = [r for r in results if not isinstance(r, BaseException)]
    failures = [r for r in results if isinstance(r, BaseException)]
    assert len(successes) == 1
    assert len(failures) == 1
    assert isinstance(failures[0], RefreshTokenInvalidError)


@pytest.mark.asyncio
async def test_assert_safe_base_url_async_offloads_dns_to_worker_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caller_thread = threading.current_thread().ident
    seen_threads: list[int | None] = []

    def fake_getaddrinfo(host: str, port: object) -> list[tuple]:
        seen_threads.append(threading.current_thread().ident)
        return [(2, 1, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr("app.core.url_guard.socket.getaddrinfo", fake_getaddrinfo)
    normalized = await assert_safe_base_url_async("https://asr.example.com/v1/")
    assert normalized == "https://asr.example.com/v1"
    assert len(seen_threads) == 1
    assert seen_threads[0] != caller_thread

    with pytest.raises(UnsafeUrlError):
        await assert_safe_base_url_async("https://127.0.0.1/v1")
