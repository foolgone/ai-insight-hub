"""认证接口（API 设计 §2）。

T4（2026-10-26）：refresh token 只通过 **HttpOnly Cookie** 下发/轮换/清除，
不再出现在响应体，前端无法用 JS 读取 → XSS 无法窃取长效凭证。

- Cookie：``HttpOnly`` + ``SameSite=Lax``（可配 strict/none）+ ``Path=/api/v1/auth``
  + ``Max-Age=JWT_REFRESH_TOKEN_EXPIRE_DAYS``；生产（HTTPS）需 ``AUTH_COOKIE_SECURE=true``；
- CSRF：``SameSite=Lax`` 使跨站 POST 不携带该 Cookie，MVP 以此作为缓解措施；
- 兼容：``/auth/refresh`` 仍接受请求体 ``refresh_token``（非浏览器客户端/旧测试），
  但浏览器路径只依赖 Cookie。
"""
from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_token_payload
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import AIInsightHubException, RefreshTokenInvalidError
from app.models import User
from app.schemas.auth import (
    AccountIdentitiesResponse,
    LoginRequest,
    LogoutRequest,
    MessageResponse,
    OAuthAuthorizeUrlResponse,
    OAuthExchangeRequest,
    OAuthProviderItem,
    OAuthProvidersResponse,
    PasswordResetRequest,
    RefreshRequest,
    RegisterRequest,
    SendEmailCodeRequest,
    SendEmailCodeResponse,
    SetPasswordRequest,
    TokenResponse,
    UserIdentityPublic,
    UserPublic,
)
from app.services import auth_service, oauth_providers, oauth_service

router = APIRouter()

_REFRESH_MAX_AGE = settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600


def _token_response(user, tokens: auth_service.TokenPair) -> TokenResponse:
    return TokenResponse(
        access_token=tokens.access_token,
        token_type="bearer",
        expires_in=tokens.expires_in,
        refresh_expires_in=tokens.refresh_expires_in,
        user=UserPublic.model_validate(user),
    )


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.AUTH_COOKIE_NAME,
        value=token,
        max_age=_REFRESH_MAX_AGE,
        path=settings.AUTH_COOKIE_PATH,
        domain=settings.AUTH_COOKIE_DOMAIN,
        secure=settings.AUTH_COOKIE_SECURE,
        httponly=True,
        samesite=settings.AUTH_COOKIE_SAMESITE,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.AUTH_COOKIE_NAME,
        path=settings.AUTH_COOKIE_PATH,
        domain=settings.AUTH_COOKIE_DOMAIN,
        secure=settings.AUTH_COOKIE_SECURE,
        httponly=True,
        samesite=settings.AUTH_COOKIE_SAMESITE,
    )


def _extract_refresh_token(request: Request, payload: RefreshRequest | None) -> str:
    token = request.cookies.get(settings.AUTH_COOKIE_NAME)
    if not token and payload is not None:
        token = payload.refresh_token
    if not token:
        raise RefreshTokenInvalidError("Missing refresh token")
    return token


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
    return request.client.host if request.client else None


@router.post(
    "/email-codes",
    response_model=SendEmailCodeResponse,
    response_model_by_alias=False,
    summary="发送 6 位邮箱验证码（注册 / 忘记密码 / 绑定邮箱）",
)
async def send_email_code(
    payload: SendEmailCodeRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
) -> SendEmailCodeResponse:
    result = await auth_service.send_email_code(
        session,
        email=str(payload.email),
        purpose=payload.purpose,
        client_ip=_client_ip(request),
    )
    return SendEmailCodeResponse(
        message="验证码已发送，请查收邮件",
        expires_in=result["expires_in"],
        cooldown=result["cooldown"],
    )


@router.post(
    "/register",
    status_code=201,
    response_model=UserPublic,
    response_model_by_alias=False,
    summary="注册",
)
async def register(
    payload: RegisterRequest,
    session: AsyncSession = Depends(get_db),
) -> UserPublic:
    user = await auth_service.register(
        session,
        email=str(payload.email),
        password=payload.password,
        name=payload.name,
        verification_code=payload.verification_code,
    )
    return UserPublic.model_validate(user)


@router.post(
    "/password/reset",
    response_model=MessageResponse,
    response_model_by_alias=False,
    summary="邮箱验证码重置密码",
)
async def reset_password(
    payload: PasswordResetRequest,
    session: AsyncSession = Depends(get_db),
) -> MessageResponse:
    await auth_service.reset_password(
        session,
        email=str(payload.email),
        verification_code=payload.verification_code,
        new_password=payload.new_password,
    )
    return MessageResponse(message="密码已重置，请使用新密码登录")


@router.post(
    "/login",
    response_model=TokenResponse,
    response_model_by_alias=False,
    summary="登录（refresh token 写入 HttpOnly Cookie）",
)
async def login(
    payload: LoginRequest,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    user, tokens = await auth_service.login(
        session, email=str(payload.email), password=payload.password
    )
    _set_refresh_cookie(response, tokens.refresh_token)
    return _token_response(user, tokens)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    response_model_by_alias=False,
    summary="刷新 Token（Cookie 轮换，旧 refresh 立即失效）",
)
async def refresh(
    request: Request,
    response: Response,
    payload: RefreshRequest | None = None,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    refresh_token = _extract_refresh_token(request, payload)
    try:
        user, tokens = await auth_service.refresh(session, refresh_token=refresh_token)
    except AIInsightHubException:
        _clear_refresh_cookie(response)
        raise
    _set_refresh_cookie(response, tokens.refresh_token)
    return _token_response(user, tokens)


@router.post(
    "/logout",
    response_model=MessageResponse,
    response_model_by_alias=False,
    summary="登出（吊销 access + refresh，并清除 Cookie）",
)
async def logout(
    request: Request,
    response: Response,
    payload: LogoutRequest | None = None,
    token_payload: dict = Depends(get_token_payload),
) -> MessageResponse:
    await auth_service.revoke_access_token(token_payload)
    refresh_token = request.cookies.get(settings.AUTH_COOKIE_NAME) or (
        payload.refresh_token if payload else None
    )
    if refresh_token:
        await auth_service.revoke_refresh_token(refresh_token)
    _clear_refresh_cookie(response)
    return MessageResponse(message="Logged out")


# --------------------------------------------------------------------------- 第三方 OAuth2 与账号绑定


def _oauth_redirect_uri(request: Request, provider: str) -> str:
    if provider == "github" and settings.GITHUB_REDIRECT_URI:
        return settings.GITHUB_REDIRECT_URI
    return str(request.url_for("oauth_callback", provider=provider))


def _frontend_redirect(path: str, params: dict[str, str]) -> RedirectResponse:
    base = settings.FRONTEND_BASE_URL.rstrip("/")
    query = urlencode(params)
    return RedirectResponse(url=f"{base}{path}?{query}", status_code=302)


@router.get(
    "/oauth/providers",
    response_model=OAuthProvidersResponse,
    response_model_by_alias=False,
    summary="查询已启用的第三方登录方式",
)
async def list_oauth_providers() -> OAuthProvidersResponse:
    items = [OAuthProviderItem(**item) for item in oauth_providers.list_enabled_providers()]
    return OAuthProvidersResponse(providers=items)


@router.get(
    "/oauth/{provider}/authorize",
    summary="发起第三方 OAuth2 登录授权（302 跳转）",
)
async def oauth_authorize(provider: str, request: Request) -> RedirectResponse:
    redirect_uri = _oauth_redirect_uri(request, provider)
    url = await oauth_service.create_authorize_url(
        provider_name=provider,
        redirect_uri=redirect_uri,
        mode="login",
    )
    return RedirectResponse(url=url, status_code=302)


@router.post(
    "/oauth/{provider}/bind-url",
    response_model=OAuthAuthorizeUrlResponse,
    response_model_by_alias=False,
    summary="获取个人中心绑定第三方账号的授权 URL（需登录）",
)
async def oauth_bind_url(
    provider: str,
    request: Request,
    user: User = Depends(get_current_user),
) -> OAuthAuthorizeUrlResponse:
    redirect_uri = _oauth_redirect_uri(request, provider)
    url = await oauth_service.create_authorize_url(
        provider_name=provider,
        redirect_uri=redirect_uri,
        mode="bind",
        bind_user_id=user.id,
    )
    return OAuthAuthorizeUrlResponse(authorize_url=url)


@router.get(
    "/oauth/{provider}/callback",
    name="oauth_callback",
    summary="第三方 OAuth2 回调（签发 60s 一次性交换码并跳回前端）",
)
async def oauth_callback(
    provider: str,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    if error or not code or not state:
        return _frontend_redirect(
            "/auth/callback",
            {
                "error": error or "OAUTH_AUTH_FAILED",
                "message": error_description or "第三方授权已取消或参数缺失",
            },
        )
    try:
        result = await oauth_service.handle_callback(
            session,
            provider_name=provider,
            code=code,
            state=state,
        )
    except AIInsightHubException as exc:
        return _frontend_redirect(
            "/auth/callback",
            {"error": exc.code.value, "message": exc.message},
        )

    if result.get("mode") == "bind":
        return _frontend_redirect(
            "/settings",
            {"oauth_bind": "success", "provider": str(result["provider"])},
        )
    return _frontend_redirect(
        "/auth/callback",
        {"code": str(result["code"]), "provider": str(result["provider"])},
    )


@router.post(
    "/oauth/exchange",
    response_model=TokenResponse,
    response_model_by_alias=False,
    summary="使用 60 秒一次性交换码换取 JWT 与 HttpOnly Refresh Cookie",
)
async def oauth_exchange(
    payload: OAuthExchangeRequest,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    user, tokens = await oauth_service.exchange_code(session, code=payload.code)
    _set_refresh_cookie(response, tokens.refresh_token)
    return _token_response(user, tokens)


@router.get(
    "/identities",
    response_model=AccountIdentitiesResponse,
    response_model_by_alias=False,
    summary="查看当前用户的第三方绑定列表与密码状态",
)
async def list_identities(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AccountIdentitiesResponse:
    rows = await oauth_service.list_identities(session, user=user)
    return AccountIdentitiesResponse(
        has_password=user.has_password,
        email=user.email,
        is_verified=bool(user.is_verified),
        identities=[UserIdentityPublic.model_validate(row) for row in rows],
    )


@router.delete(
    "/identities/{provider}",
    response_model=MessageResponse,
    response_model_by_alias=False,
    summary="解绑指定第三方账号（禁止解绑最后一个登录方式）",
)
async def unbind_identity(
    provider: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> MessageResponse:
    await oauth_service.unbind_identity(session, user=user, provider=provider)
    return MessageResponse(message=f"已解绑 {provider} 账号")


@router.post(
    "/password/set",
    response_model=MessageResponse,
    response_model_by_alias=False,
    summary="个人中心补设初始密码（纯 OAuth 用户）或修改已有密码",
)
async def set_password(
    payload: SetPasswordRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> MessageResponse:
    await oauth_service.set_or_change_password(
        session,
        user=user,
        new_password=payload.new_password,
        current_password=payload.current_password,
    )
    return MessageResponse(message="密码已更新")


__all__ = ["router"]
