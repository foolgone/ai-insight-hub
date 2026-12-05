"""第三方 OAuth2 登录编排与账号身份绑定服务。

安全要点：
- ``state`` 存 Redis（默认 5 分钟）并一次性消费，防范 CSRF；
- 登录回调不把 JWT 放入前端 URL，仅签发 60 秒一次性 ``exchange_code``，由前端 POST 换取 Token + Cookie；
- **条件自动合并**：仅当第三方邮箱 ``email_verified=True`` 且本地账号也 ``is_verified=True`` 时才自动关联，
  否则拒绝合并并引导先密码登录再手动绑定，防范预注册劫持（pre-hijacking）；
- **防锁死**：用户未设置密码且仅剩最后 1 个第三方身份时，禁止解绑。
"""
from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import ErrorCode, FrameworkErrorCode
from app.core.exceptions import (
    AIInsightHubException,
    LastLoginMethodError,
    OAuthAccountConflictError,
    OAuthStateInvalidError,
    PermissionDeniedError,
    UserNotFoundError,
)
from app.core.redis import get_redis
from app.core.security import hash_password, verify_password
from app.models import User, UserIdentity
from app.ports.oauth import OAuthProviderPort, OAuthUserProfile
from app.repositories import user as user_repo
from app.repositories import user_identity as identity_repo
from app.services import auth_service, oauth_providers

OAuthMode = Literal["login", "bind"]

_STATE_PREFIX = "auth:oauth:state:"
_EXCHANGE_PREFIX = "auth:oauth:exchange:"


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _state_key(state: str) -> str:
    return f"{_STATE_PREFIX}{state}"


def _exchange_key(code: str) -> str:
    return f"{_EXCHANGE_PREFIX}{code}"


async def _pop_json(key: str) -> dict[str, Any] | None:
    redis = get_redis()
    raw = await redis.get(key)
    if not raw:
        return None
    await redis.delete(key)
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


async def create_authorize_url(
    *,
    provider_name: str,
    redirect_uri: str,
    mode: OAuthMode = "login",
    bind_user_id: uuid.UUID | None = None,
    provider: OAuthProviderPort | None = None,
) -> str:
    """生成 OAuth 授权跳转 URL 并将 ``state`` 存入 Redis。"""
    resolved = provider or oauth_providers.get_provider(provider_name)
    state = secrets.token_urlsafe(32)
    payload = {
        "provider": resolved.name,
        "mode": mode,
        "bind_user_id": str(bind_user_id) if bind_user_id else None,
        "redirect_uri": redirect_uri,
    }
    await get_redis().setex(
        _state_key(state),
        settings.OAUTH_STATE_TTL_SECONDS,
        json.dumps(payload),
    )
    return resolved.build_authorize_url(state=state, redirect_uri=redirect_uri)


async def _issue_exchange_code(*, user_id: uuid.UUID, provider: str, is_new_user: bool) -> str:
    code = secrets.token_urlsafe(32)
    payload = {
        "user_id": str(user_id),
        "provider": provider,
        "is_new_user": is_new_user,
    }
    await get_redis().setex(
        _exchange_key(code),
        settings.OAUTH_EXCHANGE_CODE_TTL_SECONDS,
        json.dumps(payload),
    )
    return code


def _sync_identity_snapshot(
    identity: UserIdentity, profile: OAuthUserProfile, now: datetime
) -> None:
    identity.provider_username = profile.username
    identity.provider_email = profile.email
    identity.provider_email_verified = profile.email_verified
    identity.avatar_url = profile.avatar_url
    identity.raw_profile = profile.raw_profile
    identity.last_login_at = now
    identity.updated_at = now


async def _handle_bind_callback(
    session: AsyncSession,
    *,
    bind_user_id: uuid.UUID,
    profile: OAuthUserProfile,
) -> dict[str, Any]:
    user = await user_repo.get_by_id(session, bind_user_id)
    if user is None or user.deleted_at is not None or not user.is_active:
        raise UserNotFoundError()

    existing_uid = await identity_repo.get_by_provider_uid(
        session, provider=profile.provider, provider_user_id=profile.provider_user_id
    )
    now = _now_naive()
    if existing_uid is not None:
        if existing_uid.user_id != user.id:
            raise OAuthAccountConflictError("该第三方账号已绑定其他用户")
        _sync_identity_snapshot(existing_uid, profile, now)
        await session.flush()
        return {"mode": "bind", "provider": profile.provider}

    existing_provider = await identity_repo.get_by_user_and_provider(
        session, user_id=user.id, provider=profile.provider
    )
    if existing_provider is not None:
        raise OAuthAccountConflictError("当前账号已绑定同平台其他账号，请先解绑")

    await identity_repo.add(
        session,
        UserIdentity(
            user_id=user.id,
            provider=profile.provider,
            provider_user_id=profile.provider_user_id,
            provider_username=profile.username,
            provider_email=profile.email,
            provider_email_verified=profile.email_verified,
            avatar_url=profile.avatar_url,
            raw_profile=profile.raw_profile,
            last_login_at=now,
        ),
    )
    if not user.avatar_url and profile.avatar_url:
        user.avatar_url = profile.avatar_url
    await session.flush()

    from app.services import audit_service

    await audit_service.record_high_risk(
        session,
        action="auth.oauth_bind",
        resource_type="user",
        user_id=user.id,
        resource_id=user.id,
        details={"provider": profile.provider, "provider_username": profile.username},
    )
    return {"mode": "bind", "provider": profile.provider}


async def _handle_login_callback(
    session: AsyncSession,
    *,
    profile: OAuthUserProfile,
) -> dict[str, Any]:
    now = _now_naive()
    existing_identity = await identity_repo.get_by_provider_uid(
        session, provider=profile.provider, provider_user_id=profile.provider_user_id
    )
    if existing_identity is not None:
        user = await user_repo.get_by_id(session, existing_identity.user_id)
        if user is None or user.deleted_at is not None:
            raise UserNotFoundError()
        if not user.is_active:
            raise PermissionDeniedError("User is inactive")
        _sync_identity_snapshot(existing_identity, profile, now)
        user.last_login_at = now
        await session.flush()

        from app.services import audit_service

        await audit_service.record_low_risk(
            session,
            action="login.oauth_success",
            resource_type="user",
            user_id=user.id,
            resource_id=user.id,
            details={"provider": profile.provider},
        )
        exchange_code = await _issue_exchange_code(
            user_id=user.id, provider=profile.provider, is_new_user=False
        )
        return {"mode": "login", "provider": profile.provider, "code": exchange_code}

    # 尚未绑定该三方账号：检查邮箱冲突与条件自动合并
    if profile.email:
        existing_user = await user_repo.get_active_by_email(session, profile.email)
        if existing_user is not None:
            if not existing_user.is_active:
                raise PermissionDeniedError("User is inactive")
            if not (profile.email_verified and existing_user.is_verified):
                raise OAuthAccountConflictError("该邮箱已注册，请先使用密码登录后在个人中心绑定第三方账号")
            await identity_repo.add(
                session,
                UserIdentity(
                    user_id=existing_user.id,
                    provider=profile.provider,
                    provider_user_id=profile.provider_user_id,
                    provider_username=profile.username,
                    provider_email=profile.email,
                    provider_email_verified=profile.email_verified,
                    avatar_url=profile.avatar_url,
                    raw_profile=profile.raw_profile,
                    last_login_at=now,
                ),
            )
            if not existing_user.avatar_url and profile.avatar_url:
                existing_user.avatar_url = profile.avatar_url
            existing_user.last_login_at = now
            await session.flush()

            from app.services import audit_service

            await audit_service.record_high_risk(
                session,
                action="auth.oauth_auto_merge",
                resource_type="user",
                user_id=existing_user.id,
                resource_id=existing_user.id,
                details={"provider": profile.provider, "email": existing_user.email},
            )
            exchange_code = await _issue_exchange_code(
                user_id=existing_user.id, provider=profile.provider, is_new_user=False
            )
            return {"mode": "login", "provider": profile.provider, "code": exchange_code}

    # 新建纯 OAuth 用户（password_hash=None）
    verified_email = profile.email if profile.email_verified else None
    new_user = await user_repo.add(
        session,
        User(
            email=verified_email,
            password_hash=None,
            name=profile.name or profile.username or f"{profile.provider}_user",
            avatar_url=profile.avatar_url,
            role="user",
            is_verified=bool(verified_email),
            email_verified_at=now if verified_email else None,
            last_login_at=now,
        ),
    )
    await identity_repo.add(
        session,
        UserIdentity(
            user_id=new_user.id,
            provider=profile.provider,
            provider_user_id=profile.provider_user_id,
            provider_username=profile.username,
            provider_email=profile.email,
            provider_email_verified=profile.email_verified,
            avatar_url=profile.avatar_url,
            raw_profile=profile.raw_profile,
            last_login_at=now,
        ),
    )
    await session.flush()

    from app.services import audit_service

    await audit_service.record_low_risk(
        session,
        action="auth.oauth_register",
        resource_type="user",
        user_id=new_user.id,
        resource_id=new_user.id,
        details={"provider": profile.provider, "email": new_user.email},
    )
    exchange_code = await _issue_exchange_code(
        user_id=new_user.id, provider=profile.provider, is_new_user=True
    )
    return {"mode": "login", "provider": profile.provider, "code": exchange_code}


async def handle_callback(
    session: AsyncSession,
    *,
    provider_name: str,
    code: str,
    state: str,
    provider: OAuthProviderPort | None = None,
) -> dict[str, Any]:
    """处理第三方 OAuth2 回调：校验一次性 state、换取用户资料并完成登录或绑定。"""
    resolved = provider or oauth_providers.get_provider(provider_name)
    state_data = await _pop_json(_state_key(state))
    if state_data is None or state_data.get("provider") != resolved.name:
        raise OAuthStateInvalidError()

    profile = await resolved.fetch_profile(
        code=code,
        redirect_uri=str(state_data["redirect_uri"]),
    )
    mode = state_data.get("mode") or "login"
    if mode == "bind":
        raw_uid = state_data.get("bind_user_id")
        if not raw_uid:
            raise OAuthStateInvalidError("绑定状态缺少用户标识")
        return await _handle_bind_callback(
            session,
            bind_user_id=uuid.UUID(str(raw_uid)),
            profile=profile,
        )
    return await _handle_login_callback(session, profile=profile)


async def exchange_code(session: AsyncSession, *, code: str) -> tuple[User, auth_service.TokenPair]:
    """使用 60 秒一次性 ``exchange_code`` 换取本地 JWT + Refresh Token 对。"""
    data = await _pop_json(_exchange_key(code.strip()))
    if data is None or not data.get("user_id"):
        raise OAuthStateInvalidError("登录凭证无效或已过期，请重新登录")

    user = await user_repo.get_by_id(session, uuid.UUID(str(data["user_id"])))
    if user is None or user.deleted_at is not None:
        raise UserNotFoundError()
    if not user.is_active:
        raise PermissionDeniedError("User is inactive")

    return user, await auth_service.issue_tokens(user)


async def list_identities(session: AsyncSession, *, user: User) -> list[UserIdentity]:
    return await identity_repo.list_by_user(session, user.id)


async def unbind_identity(session: AsyncSession, *, user: User, provider: str) -> None:
    """解绑指定第三方账号（若无密码且仅剩最后 1 个第三方身份则拒绝，防止账号锁死）。"""
    key = provider.strip().lower()
    identity = await identity_repo.get_by_user_and_provider(session, user_id=user.id, provider=key)
    if identity is None:
        raise AIInsightHubException(
            "未绑定该第三方账号",
            code=FrameworkErrorCode.HTTP_ERROR,
            status_code=404,
            details={"provider": key},
        )

    total_identities = await identity_repo.count_by_user(session, user.id)
    if not user.password_hash and total_identities <= 1:
        raise LastLoginMethodError()

    await identity_repo.delete(session, identity)

    from app.services import audit_service

    await audit_service.record_high_risk(
        session,
        action="auth.oauth_unbind",
        resource_type="user",
        user_id=user.id,
        resource_id=user.id,
        details={"provider": key},
    )


async def set_or_change_password(
    session: AsyncSession,
    *,
    user: User,
    new_password: str,
    current_password: str | None = None,
) -> None:
    """个人中心补设或修改密码：纯 OAuth 用户可直接设初始密码；已有密码需校验原密码。"""
    if user.email and user.email == settings.DEMO_ACCOUNT_EMAIL:
        raise AIInsightHubException(
            "Demo account password is protected",
            code=ErrorCode.AUTH_FORBIDDEN,
            status_code=403,
            details={"reason": "demo_account_protected"},
        )
    if user.password_hash:
        if not current_password or not verify_password(current_password, user.password_hash):
            raise AIInsightHubException(
                "当前密码不正确",
                code=FrameworkErrorCode.BAD_REQUEST,
                status_code=400,
            )

    user.password_hash = hash_password(new_password)
    user.password_updated_at = _now_naive()
    await session.flush()

    from app.services import audit_service

    await audit_service.record_high_risk(
        session,
        action="auth.password_set",
        resource_type="user",
        user_id=user.id,
        resource_id=user.id,
        details={"had_password": bool(current_password)},
    )


__all__ = [
    "OAuthMode",
    "create_authorize_url",
    "exchange_code",
    "handle_callback",
    "list_identities",
    "set_or_change_password",
    "unbind_identity",
]
