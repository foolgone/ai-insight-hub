"""第三方 OAuth2 提供方实现与注册表。

扩展方式：新增 Google / 飞书 / 微信等提供方时，只需实现 ``OAuthProviderPort`` 并注册到
``_PROVIDERS`` 即可，无需改动核心登录编排或数据库表结构。
"""
from __future__ import annotations

from urllib.parse import urlencode

import httpx
from loguru import logger

from app.core.config import settings
from app.core.exceptions import OAuthAuthFailedError, OAuthProviderUnsupportedError
from app.ports.oauth import OAuthProviderPort, OAuthUserProfile

_GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
_GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
_GITHUB_USER_URL = "https://api.github.com/user"
_GITHUB_EMAILS_URL = "https://api.github.com/user/emails"


class GitHubOAuthProvider:
    """GitHub OAuth2 提供方（scope: ``read:user user:email``）。"""

    name = "github"
    display_name = "GitHub"

    def is_configured(self) -> bool:
        return bool(settings.GITHUB_CLIENT_ID and settings.GITHUB_CLIENT_SECRET)

    def build_authorize_url(self, *, state: str, redirect_uri: str) -> str:
        params = urlencode(
            {
                "client_id": settings.GITHUB_CLIENT_ID,
                "redirect_uri": redirect_uri,
                "scope": "read:user user:email",
                "state": state,
            }
        )
        return f"{_GITHUB_AUTHORIZE_URL}?{params}"

    async def fetch_profile(self, *, code: str, redirect_uri: str) -> OAuthUserProfile:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                token_resp = await client.post(
                    _GITHUB_TOKEN_URL,
                    data={
                        "client_id": settings.GITHUB_CLIENT_ID,
                        "client_secret": settings.GITHUB_CLIENT_SECRET,
                        "code": code,
                        "redirect_uri": redirect_uri,
                    },
                    headers={"Accept": "application/json"},
                )
                token_resp.raise_for_status()
                token_data = token_resp.json()
                access_token = token_data.get("access_token")
                if not access_token:
                    err = (
                        token_data.get("error_description") or token_data.get("error") or "no_token"
                    )
                    raise OAuthAuthFailedError(f"GitHub 授权换取令牌失败：{err}")

                auth_headers = {
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                }
                user_resp = await client.get(_GITHUB_USER_URL, headers=auth_headers)
                user_resp.raise_for_status()
                user_data = user_resp.json()

                provider_uid = user_data.get("id")
                if provider_uid is None:
                    raise OAuthAuthFailedError("GitHub 未返回用户唯一标识")

                email, email_verified = await self._resolve_email(client, auth_headers, user_data)
        except OAuthAuthFailedError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.opt(exception=exc).warning("github oauth fetch_profile failed")
            raise OAuthAuthFailedError("GitHub 授权通信失败，请稍后重试") from exc

        return OAuthUserProfile(
            provider=self.name,
            provider_user_id=str(provider_uid),
            username=user_data.get("login"),
            name=user_data.get("name") or user_data.get("login"),
            email=email,
            email_verified=email_verified,
            avatar_url=user_data.get("avatar_url"),
            raw_profile={
                "id": user_data.get("id"),
                "login": user_data.get("login"),
                "name": user_data.get("name"),
                "html_url": user_data.get("html_url"),
                "avatar_url": user_data.get("avatar_url"),
            },
        )

    @staticmethod
    async def _resolve_email(
        client: httpx.AsyncClient,
        headers: dict[str, str],
        user_data: dict,
    ) -> tuple[str | None, bool]:
        """优先从 ``/user/emails`` 获取 primary+verified 邮箱，退化到任意 verified 邮箱。"""
        try:
            resp = await client.get(_GITHUB_EMAILS_URL, headers=headers)
            if resp.status_code == 200:
                emails = resp.json()
                if isinstance(emails, list):
                    for item in emails:
                        if item.get("primary") and item.get("verified") and item.get("email"):
                            return str(item["email"]).strip().lower(), True
                    for item in emails:
                        if item.get("verified") and item.get("email"):
                            return str(item["email"]).strip().lower(), True
        except Exception as exc:  # noqa: BLE001 - /user/emails 失败时降级用 profile 公开邮箱
            logger.warning("github /user/emails fallback: {}", exc)

        public_email = user_data.get("email")
        if public_email:
            return str(public_email).strip().lower(), False
        return None, False


_PROVIDERS: dict[str, OAuthProviderPort] = {
    "github": GitHubOAuthProvider(),
}


def list_enabled_providers() -> list[dict[str, str]]:
    """列出所有已完成配置的第三方登录方式（供前端动态渲染登录按钮）。"""
    return [
        {"provider": provider.name, "name": provider.display_name}
        for provider in _PROVIDERS.values()
        if provider.is_configured()
    ]


def get_provider(name: str) -> OAuthProviderPort:
    key = (name or "").strip().lower()
    provider = _PROVIDERS.get(key)
    if provider is None or not provider.is_configured():
        raise OAuthProviderUnsupportedError(details={"provider": key})
    return provider


__all__ = [
    "GitHubOAuthProvider",
    "get_provider",
    "list_enabled_providers",
]
