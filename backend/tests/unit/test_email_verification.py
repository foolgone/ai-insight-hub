"""邮箱异步发信、6 位验证码防刷与认证注册/重置密码单元测试。"""
from __future__ import annotations

import re
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.core.config import settings
from app.core.exceptions import (
    AuthenticationError,
    EmailCodeInvalidError,
    EmailSendFailedError,
    RateLimitExceededError,
    UserEmailExistsError,
)
from app.core.security import verify_password
from app.services import auth_service, email_service, verification_code_service

pytestmark = pytest.mark.unit


class _FakeRedis:
    """最小异步 Redis 替身，支持 Hash / TTL / INCR / SETEX / DELETE。"""

    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.ttls: dict[str, int] = {}

    async def ttl(self, key: str) -> int:
        if key not in self.kv and key not in self.hashes:
            return -2
        return self.ttls.get(key, -1)

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def setex(self, key: str, seconds: int, value: str) -> bool:
        self.kv[key] = value
        self.ttls[key] = seconds
        return True

    async def incr(self, key: str) -> int:
        val = int(self.kv.get(key) or 0) + 1
        self.kv[key] = str(val)
        return val

    async def expire(self, key: str, seconds: int) -> bool:
        self.ttls[key] = seconds
        return True

    async def hset(self, key: str, mapping: dict[str, str]) -> int:
        bucket = self.hashes.setdefault(key, {})
        bucket.update(mapping)
        return len(mapping)

    async def hgetall(self, key: str) -> dict[str, str]:
        return dict(self.hashes.get(key, {}))

    async def hincrby(self, key: str, field: str, amount: int) -> int:
        bucket = self.hashes.setdefault(key, {})
        val = int(bucket.get(field) or 0) + amount
        bucket[field] = str(val)
        return val

    async def delete(self, key: str) -> int:
        removed = 0
        if key in self.kv:
            del self.kv[key]
            removed += 1
        if key in self.hashes:
            del self.hashes[key]
            removed += 1
        self.ttls.pop(key, None)
        return removed


class _CapturingSender:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[dict[str, str | None]] = []

    async def send(
        self,
        *,
        to: str,
        subject: str,
        text_body: str,
        html_body: str | None = None,
    ) -> bool:
        if self.fail:
            raise EmailSendFailedError("smtp down")
        self.sent.append(
            {"to": to, "subject": subject, "text_body": text_body, "html_body": html_body}
        )
        return True


def _extract_code(text: str) -> str:
    match = re.search(r"\b(\d{6})\b", text)
    assert match is not None
    return match.group(1)


# --------------------------------------------------------------------------- SmtpEmailSender


@pytest.mark.asyncio
async def test_smtp_sender_dev_fallback_when_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "SMTP_USER", "")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")

    sender = email_service.SmtpEmailSender()
    delivered = await sender.send(to="a@example.com", subject="hi", text_body="code 123456")
    assert delivered is False


@pytest.mark.asyncio
async def test_smtp_sender_prod_raises_when_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "SMTP_USER", "")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")

    sender = email_service.SmtpEmailSender()
    with pytest.raises(EmailSendFailedError):
        await sender.send(to="a@example.com", subject="hi", text_body="code 123456")


@pytest.mark.asyncio
async def test_smtp_sender_uses_ssl_on_port_465(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.qq.com")
    monkeypatch.setattr(settings, "SMTP_PORT", 465)
    monkeypatch.setattr(settings, "SMTP_USER", "bot@qq.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "secret")
    monkeypatch.setattr(settings, "SMTP_USE_SSL", False)

    mock_send = AsyncMock()
    with patch.object(email_service.aiosmtplib, "send", mock_send):
        delivered = await email_service.SmtpEmailSender().send(
            to="u@example.com",
            subject="测试",
            text_body="123456",
            html_body="<p>123456</p>",
        )
    assert delivered is True
    kwargs = mock_send.await_args.kwargs
    assert kwargs["use_tls"] is True
    assert kwargs["start_tls"] is False


# --------------------------------------------------------------------------- verification_code


@pytest.mark.asyncio
async def test_send_and_verify_code_single_use_and_hashed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_redis = _FakeRedis()
    sender = _CapturingSender()
    monkeypatch.setattr(verification_code_service, "get_redis", lambda: fake_redis)

    res = await verification_code_service.send_verification_code(
        email="User@Example.com",
        purpose="register",
        client_ip="1.2.3.4",
        sender=sender,
    )
    assert res["expires_in"] == settings.EMAIL_CODE_TTL_SECONDS
    assert len(sender.sent) == 1
    code = _extract_code(str(sender.sent[0]["text_body"]))

    # Redis 仅存哈希，不存明文
    stored = fake_redis.hashes["auth:vcode:register:user@example.com"]
    assert stored["code_hash"] != code
    assert code not in stored["code_hash"]

    # 跨 purpose 不可复用
    with pytest.raises(EmailCodeInvalidError):
        await verification_code_service.verify_and_consume(
            email="user@example.com",
            code=code,
            purpose="reset_password",
        )

    # 正确校验并原子消费
    await verification_code_service.verify_and_consume(
        email="user@example.com",
        code=code,
        purpose="register",
    )

    # 重复使用必须失败
    with pytest.raises(EmailCodeInvalidError):
        await verification_code_service.verify_and_consume(
            email="user@example.com",
            code=code,
            purpose="register",
        )


@pytest.mark.asyncio
async def test_verification_code_cooldown_and_max_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_redis = _FakeRedis()
    sender = _CapturingSender()
    monkeypatch.setattr(verification_code_service, "get_redis", lambda: fake_redis)
    monkeypatch.setattr(settings, "EMAIL_CODE_MAX_ATTEMPTS", 3)

    await verification_code_service.send_verification_code(
        email="limit@example.com",
        purpose="register",
        client_ip="1.2.3.4",
        sender=sender,
    )
    # 冷却期内重发被 429 拦截
    with pytest.raises(RateLimitExceededError):
        await verification_code_service.send_verification_code(
            email="limit@example.com",
            purpose="register",
            client_ip="1.2.3.4",
            sender=sender,
        )

    # 连续 3 次输错自动作废
    for _ in range(3):
        with pytest.raises(EmailCodeInvalidError):
            await verification_code_service.verify_and_consume(
                email="limit@example.com",
                code="000000",
                purpose="register",
            )
    assert "auth:vcode:register:limit@example.com" not in fake_redis.hashes


@pytest.mark.asyncio
async def test_send_failure_clears_redis_code(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_redis = _FakeRedis()
    sender = _CapturingSender(fail=True)
    monkeypatch.setattr(verification_code_service, "get_redis", lambda: fake_redis)

    with pytest.raises(EmailSendFailedError):
        await verification_code_service.send_verification_code(
            email="err@example.com",
            purpose="register",
            client_ip="1.2.3.4",
            sender=sender,
        )
    assert "auth:vcode:register:err@example.com" not in fake_redis.hashes
    assert "auth:vcode:cooldown:register:err@example.com" not in fake_redis.kv


# --------------------------------------------------------------------------- auth_service


@pytest.mark.asyncio
async def test_send_email_code_checks_duplicates_and_prevents_reset_enumeration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_redis = _FakeRedis()
    sender = _CapturingSender()
    monkeypatch.setattr(verification_code_service, "get_redis", lambda: fake_redis)

    existing_user = SimpleNamespace(id=uuid.uuid4(), email="taken@example.com")
    monkeypatch.setattr(
        auth_service,
        "get_user_by_email",
        AsyncMock(side_effect=lambda _s, e: existing_user if e == "taken@example.com" else None),
    )

    with pytest.raises(UserEmailExistsError):
        await auth_service.send_email_code(
            None,  # type: ignore[arg-type]
            email="taken@example.com",
            purpose="register",
            sender=sender,
        )

    # reset_password 对不存在邮箱静默成功且不真实发信（防枚举）
    res = await auth_service.send_email_code(
        None,  # type: ignore[arg-type]
        email="ghost@example.com",
        purpose="reset_password",
        sender=sender,
    )
    assert res["expires_in"] > 0
    assert sender.sent == []


@pytest.mark.asyncio
async def test_register_with_verification_required_and_reset_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_redis = _FakeRedis()
    sender = _CapturingSender()
    monkeypatch.setattr(verification_code_service, "get_redis", lambda: fake_redis)
    monkeypatch.setattr(settings, "EMAIL_VERIFICATION_REQUIRED", True)
    monkeypatch.setattr(auth_service, "get_user_by_email", AsyncMock(return_value=None))

    added_users: list[object] = []

    async def fake_add(_session, user):
        user.id = uuid.uuid4()
        user.is_active = True
        added_users.append(user)
        return user

    monkeypatch.setattr(auth_service.user_repo, "add", fake_add)
    from app.services import audit_service

    monkeypatch.setattr(audit_service, "record_low_risk", AsyncMock())
    high_risk_mock = AsyncMock()
    monkeypatch.setattr(audit_service, "record_high_risk", high_risk_mock)

    # 缺少验证码被拒绝
    with pytest.raises(EmailCodeInvalidError):
        await auth_service.register(
            SimpleNamespace(flush=AsyncMock()),  # type: ignore[arg-type]
            email="new@example.com",
            password="Password123!",
        )

    # 发码 + 正确注册
    await verification_code_service.send_verification_code(
        email="new@example.com",
        purpose="register",
        sender=sender,
    )
    reg_code = _extract_code(str(sender.sent[-1]["text_body"]))
    created = await auth_service.register(
        SimpleNamespace(flush=AsyncMock()),  # type: ignore[arg-type]
        email="New@Example.com",
        password="Password123!",
        name="New User",
        verification_code=reg_code,
    )
    assert created.email == "new@example.com"
    assert created.is_verified is True
    assert created.email_verified_at is not None

    # 重置密码
    monkeypatch.setattr(auth_service, "get_user_by_email", AsyncMock(return_value=created))
    await verification_code_service.send_verification_code(
        email="new@example.com",
        purpose="reset_password",
        sender=sender,
    )
    reset_code = _extract_code(str(sender.sent[-1]["text_body"]))
    await auth_service.reset_password(
        SimpleNamespace(flush=AsyncMock()),  # type: ignore[arg-type]
        email="new@example.com",
        verification_code=reset_code,
        new_password="NewPassword456!",
    )
    assert verify_password("NewPassword456!", str(created.password_hash))
    assert high_risk_mock.await_count == 1


@pytest.mark.asyncio
async def test_login_rejects_passwordless_oauth_user(monkeypatch: pytest.MonkeyPatch) -> None:
    oauth_user = SimpleNamespace(
        id=uuid.uuid4(),
        email="gh@example.com",
        password_hash=None,
        is_active=True,
    )
    monkeypatch.setattr(auth_service, "get_user_by_email", AsyncMock(return_value=oauth_user))

    with pytest.raises(AuthenticationError):
        await auth_service.login(
            None,  # type: ignore[arg-type]
            email="gh@example.com",
            password="any-password",
        )
