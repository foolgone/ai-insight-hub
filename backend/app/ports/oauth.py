"""第三方 OAuth2 登录抽象端口（不包含具体厂商 HTTP 细节）。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class OAuthUserProfile:
    """归一化后的第三方用户信息。"""

    provider: str
    provider_user_id: str
    username: str | None = None
    name: str | None = None
    email: str | None = None
    email_verified: bool = False
    avatar_url: str | None = None
    raw_profile: dict[str, Any] | None = None


@runtime_checkable
class OAuthProviderPort(Protocol):
    """第三方 OAuth2 提供方抽象接口。"""

    name: str
    display_name: str

    def is_configured(self) -> bool:
        """是否已配置该提供方的 client_id / client_secret。"""
        ...

    def build_authorize_url(self, *, state: str, redirect_uri: str) -> str:
        """构造跳转第三方授权页的完整 URL。"""
        ...

    async def fetch_profile(self, *, code: str, redirect_uri: str) -> OAuthUserProfile:
        """使用授权码换取第三方 access_token 并拉取归一化用户信息。"""
        ...


__all__ = ["OAuthProviderPort", "OAuthUserProfile"]
