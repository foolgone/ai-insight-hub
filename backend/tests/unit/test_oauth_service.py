"""GitHub OAuth2 登录、条件自动合并、一次性交换码与个人中心绑定/解绑/设密单测。"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.config import settings
from app.core.exceptions import (
    AIInsightHubException,
    LastLoginMethodError,
    OAuthAccountConflictError,
    OAuthAuthFailedError,
    OAuthProviderUnsupportedError,
    OAuthStateInvalidError,
)
from app.core.security import hash_password, verify_password
from app.ports.oauth import OAuthUserProfile
from app.services import oauth_providers, oauth_service

pytestmark = pytest.mark.unit


class _FakeRedis:
    def __init__(self) -> None:
        self.kv: dict[str, str] = {}

    async def setex(self, key: str, _seconds: int, value: str) -> bool:
        self.kv[key] = value
        return True

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def delete(self, key: str) -> int:
        return 1 if self.kv.pop(key, None) is not None else 0


class _FakeProvider:
    name = "github"
    display_name = "GitHub"

    def __init__(self, profile: OAuthUserProfile) -> None:
        self.profile = profile

    def is_configured(self) -> bool:
        return True

    def build_authorize_url(self, *, state: str, redirect_uri: str) -> str:
        return f"https://github.com/login/oauth/authorize?state={state}&redirect_uri={redirect_uri}"

    async def fetch_profile(self, *, code: str, redirect_uri: str) -> OAuthUserProfile:
        assert code == "gh-code"
        return self.profile


# --------------------------------------------------------------------------- GitHubOAuthProvider


def test_list_enabled_providers_hides_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GITHUB_CLIENT_ID", "")
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", "")
    assert oauth_providers.list_enabled_providers() == []
    with pytest.raises(OAuthProviderUnsupportedError):
        oauth_providers.get_provider("github")

    monkeypatch.setattr(settings, "GITHUB_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", "csecret")
    assert oauth_providers.list_enabled_providers() == [{"provider": "github", "name": "GitHub"}]
    url = oauth_providers.get_provider("github").build_authorize_url(
        state="st1", redirect_uri="https://app.test/cb"
    )
    assert "client_id=cid" in url
    assert "state=st1" in url


@pytest.mark.asyncio
async def test_github_provider_fetches_primary_verified_email(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "GITHUB_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", "csecret")

    token_resp = MagicMock(
        status_code=200,
        json=MagicMock(return_value={"access_token": "gho_123"}),
        raise_for_status=MagicMock(),
    )
    user_resp = MagicMock(
        status_code=200,
        json=MagicMock(
            return_value={
                "id": 9988,
                "login": "octocat",
                "name": "Octo Cat",
                "avatar_url": "https://avatars.example/1.png",
                "email": None,
            }
        ),
        raise_for_status=MagicMock(),
    )
    emails_resp = MagicMock(
        status_code=200,
        json=MagicMock(
            return_value=[
                {"email": "alt@example.com", "primary": False, "verified": True},
                {"email": "Primary@Example.com", "primary": True, "verified": True},
            ]
        ),
    )

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=token_resp)
    mock_client.get = AsyncMock(side_effect=[user_resp, emails_resp])
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_client

    with patch.object(oauth_providers.httpx, "AsyncClient", return_value=mock_cm):
        profile = await oauth_providers.GitHubOAuthProvider().fetch_profile(
            code="c1", redirect_uri="https://app.test/cb"
        )

    assert profile.provider == "github"
    assert profile.provider_user_id == "9988"
    assert profile.email == "primary@example.com"
    assert profile.email_verified is True
    assert profile.username == "octocat"


@pytest.mark.asyncio
async def test_github_provider_raises_on_missing_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GITHUB_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", "csecret")

    bad_resp = MagicMock(
        status_code=200,
        json=MagicMock(return_value={"error": "bad_verification_code"}),
        raise_for_status=MagicMock(),
    )
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=bad_resp)
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_client

    with patch.object(oauth_providers.httpx, "AsyncClient", return_value=mock_cm):
        with pytest.raises(OAuthAuthFailedError):
            await oauth_providers.GitHubOAuthProvider().fetch_profile(
                code="bad", redirect_uri="https://app.test/cb"
            )


# --------------------------------------------------------------------------- oauth_service


@pytest.mark.asyncio
async def test_oauth_new_user_flow_and_single_use_exchange_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_redis = _FakeRedis()
    monkeypatch.setattr(oauth_service, "get_redis", lambda: fake_redis)
    from app.services import audit_service

    monkeypatch.setattr(audit_service, "record_low_risk", AsyncMock())

    profile = OAuthUserProfile(
        provider="github",
        provider_user_id="gh-100",
        username="dev1",
        name="Dev One",
        email="dev1@example.com",
        email_verified=True,
        avatar_url="https://img/1.png",
    )
    provider = _FakeProvider(profile)

    url = await oauth_service.create_authorize_url(
        provider_name="github",
        redirect_uri="https://app.test/cb",
        provider=provider,
    )
    state = url.split("state=")[1].split("&")[0]

    monkeypatch.setattr(
        oauth_service.identity_repo, "get_by_provider_uid", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        oauth_service.user_repo, "get_active_by_email", AsyncMock(return_value=None)
    )

    created_users: list[object] = []

    async def fake_add_user(_session, user):
        user.id = uuid.uuid4()
        user.is_active = True
        user.deleted_at = None
        created_users.append(user)
        return user

    monkeypatch.setattr(oauth_service.user_repo, "add", fake_add_user)
    monkeypatch.setattr(oauth_service.identity_repo, "add", AsyncMock())

    session = SimpleNamespace(flush=AsyncMock())
    result = await oauth_service.handle_callback(
        session,  # type: ignore[arg-type]
        provider_name="github",
        code="gh-code",
        state=state,
        provider=provider,
    )
    assert result["mode"] == "login"
    exchange_code = result["code"]

    # state 不可重放
    with pytest.raises(OAuthStateInvalidError):
        await oauth_service.handle_callback(
            session,  # type: ignore[arg-type]
            provider_name="github",
            code="gh-code",
            state=state,
            provider=provider,
        )

    # exchange_code 换取 Token 对且一次性消费
    user = created_users[0]
    assert user.password_hash is None  # type: ignore[attr-defined]
    assert user.is_verified is True  # type: ignore[attr-defined]
    monkeypatch.setattr(oauth_service.user_repo, "get_by_id", AsyncMock(return_value=user))

    exchanged_user, tokens = await oauth_service.exchange_code(
        session, code=exchange_code  # type: ignore[arg-type]
    )
    assert exchanged_user.id == user.id  # type: ignore[attr-defined]
    assert tokens.access_token

    with pytest.raises(OAuthStateInvalidError):
        await oauth_service.exchange_code(session, code=exchange_code)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_conditional_auto_merge_requires_both_sides_verified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_redis = _FakeRedis()
    monkeypatch.setattr(oauth_service, "get_redis", lambda: fake_redis)
    from app.services import audit_service

    high_risk_mock = AsyncMock()
    monkeypatch.setattr(audit_service, "record_high_risk", high_risk_mock)
    monkeypatch.setattr(
        oauth_service.identity_repo, "get_by_provider_uid", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(oauth_service.identity_repo, "add", AsyncMock())

    session = SimpleNamespace(flush=AsyncMock())

    # 1) 本地账号未验证 → 拒绝自动合并（防预注册劫持）
    unverified_local = SimpleNamespace(
        id=uuid.uuid4(),
        email="same@example.com",
        is_active=True,
        is_verified=False,
        avatar_url=None,
    )
    monkeypatch.setattr(
        oauth_service.user_repo, "get_active_by_email", AsyncMock(return_value=unverified_local)
    )
    provider = _FakeProvider(
        OAuthUserProfile(
            provider="github",
            provider_user_id="gh-200",
            email="same@example.com",
            email_verified=True,
        )
    )
    url1 = await oauth_service.create_authorize_url(
        provider_name="github", redirect_uri="https://app.test/cb", provider=provider
    )
    state1 = url1.split("state=")[1].split("&")[0]
    with pytest.raises(OAuthAccountConflictError):
        await oauth_service.handle_callback(
            session,  # type: ignore[arg-type]
            provider_name="github",
            code="gh-code",
            state=state1,
            provider=provider,
        )

    # 2) 双方均已验证 → 允许自动合并并记录高危审计
    verified_local = SimpleNamespace(
        id=uuid.uuid4(),
        email="same@example.com",
        is_active=True,
        is_verified=True,
        avatar_url=None,
    )
    monkeypatch.setattr(
        oauth_service.user_repo, "get_active_by_email", AsyncMock(return_value=verified_local)
    )
    url2 = await oauth_service.create_authorize_url(
        provider_name="github", redirect_uri="https://app.test/cb", provider=provider
    )
    state2 = url2.split("state=")[1].split("&")[0]
    res = await oauth_service.handle_callback(
        session,  # type: ignore[arg-type]
        provider_name="github",
        code="gh-code",
        state=state2,
        provider=provider,
    )
    assert res["code"]
    assert high_risk_mock.await_count == 1


@pytest.mark.asyncio
async def test_unbind_prevents_lockout_and_set_password_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import audit_service

    monkeypatch.setattr(audit_service, "record_high_risk", AsyncMock())
    session = SimpleNamespace(flush=AsyncMock())

    oauth_only_user = SimpleNamespace(
        id=uuid.uuid4(),
        email="oauth@example.com",
        password_hash=None,
        password_updated_at=None,
    )
    identity = SimpleNamespace(id=uuid.uuid4(), user_id=oauth_only_user.id, provider="github")
    monkeypatch.setattr(
        oauth_service.identity_repo, "get_by_user_and_provider", AsyncMock(return_value=identity)
    )
    monkeypatch.setattr(oauth_service.identity_repo, "count_by_user", AsyncMock(return_value=1))
    delete_mock = AsyncMock()
    monkeypatch.setattr(oauth_service.identity_repo, "delete", delete_mock)

    # 无密码且仅剩最后 1 个第三方身份 → 禁止解绑
    with pytest.raises(LastLoginMethodError):
        await oauth_service.unbind_identity(
            session, user=oauth_only_user, provider="github"  # type: ignore[arg-type]
        )

    # 补设初始密码（无需原密码）
    await oauth_service.set_or_change_password(
        session, user=oauth_only_user, new_password="InitPassword123!"  # type: ignore[arg-type]
    )
    assert verify_password("InitPassword123!", str(oauth_only_user.password_hash))

    # 已有密码后允许解绑
    await oauth_service.unbind_identity(
        session, user=oauth_only_user, provider="github"  # type: ignore[arg-type]
    )
    assert delete_mock.await_count == 1

    # 已有密码再改密必须校验原密码
    oauth_only_user.password_hash = hash_password("InitPassword123!")
    with pytest.raises(AIInsightHubException):
        await oauth_service.set_or_change_password(
            session,
            user=oauth_only_user,  # type: ignore[arg-type]
            current_password="wrong",
            new_password="AnotherPassword123!",
        )
