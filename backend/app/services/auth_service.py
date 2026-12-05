"""认证服务（API 设计 §2）。"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import (
    AIInsightHubException,
    AuthenticationError,
    EmailCodeInvalidError,
    PermissionDeniedError,
    RefreshTokenInvalidError,
    UserEmailExistsError,
)
from app.core.redis import blacklist_token, consume_token_once
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    token_remaining_seconds,
    verify_password,
)
from app.models import User
from app.ports.email import EmailSenderPort
from app.repositories import user as user_repo
from app.services import verification_code_service
from app.services.verification_code_service import VerificationPurpose


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    refresh_expires_in: int


def _now_naive() -> datetime:
    """数据库 TIMESTAMP 无时区，统一存 UTC 朴素时间。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    return await user_repo.get_active_by_email(session, email)


async def send_email_code(
    session: AsyncSession,
    *,
    email: str,
    purpose: VerificationPurpose,
    client_ip: str | None = None,
    sender: EmailSenderPort | None = None,
) -> dict[str, int]:
    """发送邮箱 6 位验证码（按用途做存在性检查与防枚举处理）。"""
    normalized = email.strip().lower()
    existing = await get_user_by_email(session, normalized)
    if purpose == "register" and existing is not None:
        raise UserEmailExistsError(details={"email": normalized})

    suppress_delivery = purpose == "reset_password" and existing is None
    return await verification_code_service.send_verification_code(
        email=normalized,
        purpose=purpose,
        client_ip=client_ip,
        sender=sender,
        suppress_delivery=suppress_delivery,
    )


async def register(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    name: str | None = None,
    verification_code: str | None = None,
) -> User:
    """注册：邮箱唯一（大小写不敏感），密码 bcrypt 哈希，默认角色 user。

    - 生产开启 ``EMAIL_VERIFICATION_REQUIRED=true`` 或请求携带了 ``verification_code`` 时，
      必须通过 6 位邮箱验证码校验，注册成功即置 ``is_verified=True``。
    """
    normalized = email.strip().lower()
    if await get_user_by_email(session, normalized) is not None:
        raise UserEmailExistsError(details={"email": normalized})

    verified = False
    verified_at: datetime | None = None
    if settings.EMAIL_VERIFICATION_REQUIRED or verification_code is not None:
        if not verification_code:
            raise EmailCodeInvalidError("请先输入邮箱验证码")
        await verification_code_service.verify_and_consume(
            email=normalized,
            code=verification_code,
            purpose="register",
        )
        verified = True
        verified_at = _now_naive()

    now = _now_naive()
    user = await user_repo.add(
        session,
        User(
            email=normalized,
            password_hash=hash_password(password),
            name=name,
            role="user",
            is_verified=verified,
            email_verified_at=verified_at,
            password_updated_at=now,
        ),
    )
    from app.services import audit_service

    await audit_service.record_low_risk(
        session,
        action="auth.register",
        resource_type="user",
        user_id=user.id,
        resource_id=user.id,
        details={"email": user.email, "email_verified": verified},
    )
    return user


async def reset_password(
    session: AsyncSession,
    *,
    email: str,
    verification_code: str,
    new_password: str,
) -> None:
    """通过邮箱验证码重置密码（校验通过后写入新哈希并记录高危审计）。"""
    normalized = email.strip().lower()
    await verification_code_service.verify_and_consume(
        email=normalized,
        code=verification_code,
        purpose="reset_password",
    )
    user = await get_user_by_email(session, normalized)
    if user is None or not user.is_active:
        raise EmailCodeInvalidError("验证码无效或已过期")

    now = _now_naive()
    user.password_hash = hash_password(new_password)
    user.password_updated_at = now
    if not user.is_verified:
        user.is_verified = True
        user.email_verified_at = now
    await session.flush()

    from app.services import audit_service

    await audit_service.record_high_risk(
        session,
        action="auth.password_reset",
        resource_type="user",
        user_id=user.id,
        resource_id=user.id,
        details={"email": user.email},
    )


async def issue_tokens(user: User) -> TokenPair:
    access, _, _ = create_access_token(str(user.id), user.role)
    refresh, _, _ = create_refresh_token(str(user.id), user.role)
    return TokenPair(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        refresh_expires_in=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600,
    )


async def login(session: AsyncSession, *, email: str, password: str) -> tuple[User, TokenPair]:
    user = await get_user_by_email(session, email)
    if user is None or not user.password_hash or not verify_password(password, user.password_hash):
        raise AuthenticationError("Invalid email or password")
    if not user.is_active:
        raise PermissionDeniedError("User is inactive")

    user.last_login_at = _now_naive()
    await session.flush()
    from app.services import audit_service

    await audit_service.record_low_risk(
        session,
        action="login.success",
        resource_type="user",
        user_id=user.id,
        resource_id=user.id,
        details={"email": user.email},
    )
    return user, await issue_tokens(user)


async def refresh(session: AsyncSession, *, refresh_token: str) -> tuple[User, TokenPair]:
    """刷新：校验 refresh → 原子消费旧 jti（SET NX EX 防并发重放）→ 签发新 token 对。"""
    payload = decode_token(refresh_token, "refresh")
    jti = str(payload["jti"])

    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise RefreshTokenInvalidError("Invalid refresh token subject") from exc

    if not await consume_token_once(jti, token_remaining_seconds(payload)):
        raise RefreshTokenInvalidError("Refresh token already rotated or revoked")

    user = await user_repo.get_by_id(session, user_id)
    if user is None or user.deleted_at is not None or not user.is_active:
        raise RefreshTokenInvalidError("User not available for refresh")

    return user, await issue_tokens(user)


async def revoke_access_token(payload: dict) -> None:
    await blacklist_token(str(payload["jti"]), token_remaining_seconds(payload))


async def revoke_refresh_token(refresh_token: str) -> None:
    """登出时尽量吊销 refresh；token 无效时不阻断登出（幂等）。"""
    try:
        payload = decode_token(refresh_token, "refresh")
    except AIInsightHubException:
        return
    await blacklist_token(str(payload["jti"]), token_remaining_seconds(payload))


__all__ = [
    "TokenPair",
    "get_user_by_email",
    "issue_tokens",
    "login",
    "refresh",
    "register",
    "reset_password",
    "revoke_access_token",
    "revoke_refresh_token",
    "send_email_code",
]
