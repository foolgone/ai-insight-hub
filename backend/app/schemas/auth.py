"""认证相关 Schemas（API 设计 §2）。"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import EmailStr, Field

from app.schemas.base import BaseSchema, ORMSchema

EmailCodePurpose = Literal["register", "reset_password", "bind_email"]


class SendEmailCodeRequest(BaseSchema):
    email: EmailStr
    purpose: EmailCodePurpose = "register"


class SendEmailCodeResponse(BaseSchema):
    message: str
    expires_in: int
    cooldown: int


class RegisterRequest(BaseSchema):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=100)
    verification_code: str | None = Field(default=None, min_length=6, max_length=6)


class PasswordResetRequest(BaseSchema):
    email: EmailStr
    verification_code: str = Field(min_length=6, max_length=6)
    new_password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseSchema):
    email: EmailStr
    password: str


class RefreshRequest(BaseSchema):
    # 浏览器走 HttpOnly Cookie，请求体允许为空对象 {}；非浏览器客户端可回退传 token
    refresh_token: str | None = None


class LogoutRequest(BaseSchema):
    refresh_token: str | None = None


class UserPublic(ORMSchema):
    id: uuid.UUID
    email: EmailStr | None = None
    name: str | None = None
    avatar_url: str | None = None
    role: str
    is_verified: bool = False
    has_password: bool = True
    created_at: datetime | None = None


class TokenResponse(BaseSchema):
    access_token: str
    # T4：refresh token 仅通过 HttpOnly Cookie 下发，响应体恒为 null（字段保留兼容旧客户端解析）
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int
    refresh_expires_in: int
    user: UserPublic


class MessageResponse(BaseSchema):
    message: str


class OAuthProviderItem(BaseSchema):
    provider: str
    name: str


class OAuthProvidersResponse(BaseSchema):
    providers: list[OAuthProviderItem]


class OAuthAuthorizeUrlResponse(BaseSchema):
    authorize_url: str


class OAuthExchangeRequest(BaseSchema):
    code: str = Field(min_length=8, max_length=256)


class UserIdentityPublic(ORMSchema):
    id: uuid.UUID
    provider: str
    provider_username: str | None = None
    provider_email: str | None = None
    avatar_url: str | None = None
    last_login_at: datetime | None = None
    created_at: datetime | None = None


class AccountIdentitiesResponse(BaseSchema):
    has_password: bool
    email: EmailStr | None = None
    is_verified: bool = False
    identities: list[UserIdentityPublic]


class SetPasswordRequest(BaseSchema):
    current_password: str | None = Field(default=None, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


__all__ = [
    "AccountIdentitiesResponse",
    "EmailCodePurpose",
    "LoginRequest",
    "LogoutRequest",
    "MessageResponse",
    "OAuthAuthorizeUrlResponse",
    "OAuthExchangeRequest",
    "OAuthProviderItem",
    "OAuthProvidersResponse",
    "PasswordResetRequest",
    "RefreshRequest",
    "RegisterRequest",
    "SendEmailCodeRequest",
    "SendEmailCodeResponse",
    "SetPasswordRequest",
    "TokenResponse",
    "UserIdentityPublic",
    "UserPublic",
]
