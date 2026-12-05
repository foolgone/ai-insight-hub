"""邮箱 6 位验证码服务（Redis 哈希存储 + 多层防刷限流）。

设计要点：
- 仅在 Redis 中保存 HMAC-SHA256 哈希，不存明文验证码；
- 按 ``purpose``（``register`` / ``reset_password`` / ``bind_email``）隔离键空间，防止跨用途复用；
- 60 秒单邮箱重发冷却 + 每小时单邮箱 5 次 + 每小时单 IP 20 次限流；
- 单码最多允许输错 5 次，超限立即删除作废；校验成功即原子消费。
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Literal

from app.core.config import settings
from app.core.exceptions import EmailCodeInvalidError, RateLimitExceededError
from app.core.redis import get_redis
from app.ports.email import EmailSenderPort
from app.services.email_service import default_email_sender

VerificationPurpose = Literal["register", "reset_password", "bind_email"]

_PURPOSE_LABELS: dict[VerificationPurpose, tuple[str, str]] = {
    "register": ("注册账号", "欢迎注册 AI Insight Hub"),
    "reset_password": ("重置登录密码", "您正在重置 AI Insight Hub 登录密码"),
    "bind_email": ("绑定邮箱", "您正在为 AI Insight Hub 账号绑定邮箱"),
}

_HOURLY_WINDOW_SECONDS = 3600


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _code_key(purpose: VerificationPurpose, email: str) -> str:
    return f"auth:vcode:{purpose}:{email}"


def _cooldown_key(purpose: VerificationPurpose, email: str) -> str:
    return f"auth:vcode:cooldown:{purpose}:{email}"


def _email_rate_key(email: str) -> str:
    return f"auth:vcode:rate:email:{email}"


def _ip_rate_key(client_ip: str) -> str:
    return f"auth:vcode:rate:ip:{client_ip}"


def _hash_code(purpose: VerificationPurpose, email: str, code: str) -> str:
    secret = settings.JWT_SECRET_KEY.encode("utf-8")
    msg = f"{purpose}:{email}:{code}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def _generate_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _build_email_content(
    purpose: VerificationPurpose, code: str, ttl_minutes: int
) -> tuple[str, str, str]:
    action_label, intro = _PURPOSE_LABELS[purpose]
    subject = f"【AI Insight Hub】{action_label}验证码：{code}"
    text_body = (
        f"{intro}。\n\n"
        f"您的 6 位邮箱验证码为：{code}\n"
        f"有效期 {ttl_minutes} 分钟，请勿向他人泄露。\n"
        f"如非本人操作，请忽略此邮件。"
    )
    html_body = (
        f"<div style='font-family:sans-serif;max-width:520px;margin:0 auto;padding:24px;'>"
        f"<h2 style='margin:0 0 12px;color:#0f172a;'>AI Insight Hub</h2>"
        f"<p style='color:#334155;font-size:14px;'>{intro}，您的验证码为：</p>"
        f"<div style='font-size:28px;font-weight:700;letter-spacing:6px;color:#2563eb;"
        f"background:#f1f5f9;padding:16px 24px;border-radius:8px;text-align:center;margin:16px 0;'>"
        f"{code}</div>"
        f"<p style='color:#64748b;font-size:12px;'>验证码 {ttl_minutes} 分钟内有效，请勿向他人泄露。"
        f"如非本人操作，请忽略本邮件。</p></div>"
    )
    return subject, text_body, html_body


async def _check_rate_limits(
    *, purpose: VerificationPurpose, email: str, client_ip: str | None
) -> None:
    redis = get_redis()

    cd_key = _cooldown_key(purpose, email)
    ttl = await redis.ttl(cd_key)
    if ttl and int(ttl) > 0:
        raise RateLimitExceededError(
            "发送过于频繁，请稍后再试",
            details={"retry_after": int(ttl)},
        )

    email_count = int(await redis.get(_email_rate_key(email)) or 0)
    if email_count >= settings.EMAIL_CODE_HOURLY_EMAIL_LIMIT:
        raise RateLimitExceededError(
            "该邮箱一小时内发送次数已达上限，请稍后再试",
            details={"scope": "email", "limit": settings.EMAIL_CODE_HOURLY_EMAIL_LIMIT},
        )

    if client_ip:
        ip_count = int(await redis.get(_ip_rate_key(client_ip)) or 0)
        if ip_count >= settings.EMAIL_CODE_HOURLY_IP_LIMIT:
            raise RateLimitExceededError(
                "请求过于频繁，请稍后再试",
                details={"scope": "ip", "limit": settings.EMAIL_CODE_HOURLY_IP_LIMIT},
            )


async def _record_rate_limits(
    *, purpose: VerificationPurpose, email: str, client_ip: str | None
) -> None:
    redis = get_redis()
    await redis.setex(
        _cooldown_key(purpose, email),
        settings.EMAIL_CODE_COOLDOWN_SECONDS,
        "1",
    )

    email_key = _email_rate_key(email)
    new_email_count = await redis.incr(email_key)
    if int(new_email_count) == 1:
        await redis.expire(email_key, _HOURLY_WINDOW_SECONDS)

    if client_ip:
        ip_key = _ip_rate_key(client_ip)
        new_ip_count = await redis.incr(ip_key)
        if int(new_ip_count) == 1:
            await redis.expire(ip_key, _HOURLY_WINDOW_SECONDS)


async def send_verification_code(
    *,
    email: str,
    purpose: VerificationPurpose,
    client_ip: str | None = None,
    sender: EmailSenderPort | None = None,
    suppress_delivery: bool = False,
) -> dict[str, int]:
    """生成并发送 6 位邮箱验证码。

    ``suppress_delivery=True`` 用于防邮箱枚举场景（例如重置密码时邮箱不存在）：
    仍执行 IP/冷却限流并正常返回，但静默跳过真实发信与写入验证码。
    """
    normalized = _normalize_email(email)
    await _check_rate_limits(purpose=purpose, email=normalized, client_ip=client_ip)

    ttl_seconds = settings.EMAIL_CODE_TTL_SECONDS
    cooldown_seconds = settings.EMAIL_CODE_COOLDOWN_SECONDS

    if suppress_delivery:
        await _record_rate_limits(purpose=purpose, email=normalized, client_ip=client_ip)
        return {"expires_in": ttl_seconds, "cooldown": cooldown_seconds}

    code = _generate_code()
    code_hash = _hash_code(purpose, normalized, code)
    key = _code_key(purpose, normalized)

    redis = get_redis()
    await redis.hset(key, mapping={"code_hash": code_hash, "attempts": "0"})
    await redis.expire(key, ttl_seconds)

    ttl_minutes = max(1, ttl_seconds // 60)
    subject, text_body, html_body = _build_email_content(purpose, code, ttl_minutes)
    mail_sender = sender or default_email_sender
    try:
        await mail_sender.send(
            to=normalized,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
        )
    except Exception:
        await redis.delete(key)
        raise

    await _record_rate_limits(purpose=purpose, email=normalized, client_ip=client_ip)
    return {"expires_in": ttl_seconds, "cooldown": cooldown_seconds}


async def verify_and_consume(
    *,
    email: str,
    code: str,
    purpose: VerificationPurpose,
) -> None:
    """校验 6 位验证码并在成功后原子消费；失败按次数作废并抛 ``EmailCodeInvalidError``。"""
    normalized = _normalize_email(email)
    cleaned_code = (code or "").strip()
    if len(cleaned_code) != 6 or not cleaned_code.isdigit():
        raise EmailCodeInvalidError("验证码格式不正确")

    redis = get_redis()
    key = _code_key(purpose, normalized)
    data = await redis.hgetall(key)
    stored_hash = data.get("code_hash") if data else None
    if not stored_hash:
        raise EmailCodeInvalidError("验证码无效或已过期")

    expected_hash = _hash_code(purpose, normalized, cleaned_code)
    if not hmac.compare_digest(str(stored_hash), expected_hash):
        attempts = int(await redis.hincrby(key, "attempts", 1))
        if attempts >= settings.EMAIL_CODE_MAX_ATTEMPTS:
            await redis.delete(key)
            raise EmailCodeInvalidError("验证码错误次数过多，请重新获取")
        raise EmailCodeInvalidError("验证码错误")

    await redis.delete(key)


__all__ = [
    "VerificationPurpose",
    "send_verification_code",
    "verify_and_consume",
]
