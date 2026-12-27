"""Scoped API Key 端到端集成测试（Phase 6 PR-3）。"""
from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models import ApiKey, AuditOutbox, User
from tests.factories import UserFactory, persist

pytestmark = pytest.mark.integration

API_KEYS_BASE = "/api/v1/api-keys"


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_api_key_crud_audit_and_scoped_auth_flow(
    client: AsyncClient,
    auth_headers: dict[str, str],
    test_user: User,
    db_session: AsyncSession,
) -> None:
    # 1. 创建 Scoped API Key（rag:read + dataset:read）
    create_resp = await client.post(
        API_KEYS_BASE,
        headers=auth_headers,
        json={
            "name": "CI Regression Bot",
            "description": "Nightly RAG read key",
            "scopes": ["rag:read", "dataset:read"],
            "expires_in_days": 30,
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    raw_key = created["raw_key"]
    key_id = created["id"]
    assert raw_key.startswith("aiih_live_")
    assert created["key_prefix"] == raw_key[:14]
    assert created["scopes"] == ["rag:read", "dataset:read"]
    assert created["is_active"] is True
    assert created["usage_count"] == 0
    assert created["expires_at"] is not None
    assert "key_hash" not in created

    # 2. 列表接口不回传明文 raw_key
    list_resp = await client.get(API_KEYS_BASE, headers=auth_headers)
    assert list_resp.status_code == 200
    items = list_resp.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == key_id
    assert "raw_key" not in items[0]
    assert "key_hash" not in items[0]

    # 3. 使用 Authorization: Bearer aiih_live_... 访问已授权的 rag:read 端点
    rag_list_resp = await client.get("/api/v1/rag/evaluations", headers=_bearer(raw_key))
    assert rag_list_resp.status_code == 200, rag_list_resp.text

    # 4. 使用 X-API-Key 访问已授权的 dataset:read 端点
    ds_list_resp = await client.get("/api/v1/qa-datasets", headers={"X-API-Key": raw_key})
    assert ds_list_resp.status_code == 200, ds_list_resp.text

    # 5. 未授权的 Scope 被拒绝（403 API_KEY_SCOPE_DENIED）
    obs_denied = await client.get("/api/v1/observability/overview", headers=_bearer(raw_key))
    assert obs_denied.status_code == 403
    assert obs_denied.json()["error"]["code"] == "API_KEY_SCOPE_DENIED"

    eval_denied = await client.post(
        "/api/v1/rag/evaluations",
        headers={"X-API-Key": raw_key},
        json={
            "dataset_version_id": str(uuid.uuid4()),
            "execution_mode": "retrieve",
            "adapter": "knowledge_base",
        },
    )
    assert eval_denied.status_code == 403
    assert eval_denied.json()["error"]["code"] == "API_KEY_SCOPE_DENIED"

    # 6. JWT-only 敏感端点一律拒绝 API Key（403 API_KEY_SCOPE_DENIED）
    for sensitive_path in (
        API_KEYS_BASE,
        "/api/v1/users/me",
        "/api/v1/users/me/llm-credential",
        "/api/v1/auth/identities",
    ):
        resp = await client.get(sensitive_path, headers=_bearer(raw_key))
        assert resp.status_code == 403, f"expected 403 for {sensitive_path}, got {resp.status_code}"
        assert resp.json()["error"]["code"] == "API_KEY_SCOPE_DENIED"

    # 7. 验证 usage_count 与 last_used_at 已累加
    refreshed_key = await db_session.get(ApiKey, uuid.UUID(key_id))
    assert refreshed_key is not None
    assert (refreshed_key.usage_count or 0) >= 2
    assert refreshed_key.last_used_at is not None

    # 8. 吊销 API Key
    del_resp = await client.delete(f"{API_KEYS_BASE}/{key_id}", headers=auth_headers)
    assert del_resp.status_code == 204

    # 吊销后立即失效（401 API_KEY_INVALID）
    after_revoke = await client.get("/api/v1/rag/evaluations", headers=_bearer(raw_key))
    assert after_revoke.status_code == 401
    assert after_revoke.json()["error"]["code"] == "API_KEY_INVALID"

    # 9. 验证高风险审计 outbox 记录了 create 与 revoke
    outbox_rows = (
        (
            await db_session.execute(
                select(AuditOutbox).where(
                    AuditOutbox.resource_type == "api_key",
                    AuditOutbox.resource_id == uuid.UUID(key_id),
                )
            )
        )
        .scalars()
        .all()
    )
    actions = {row.action for row in outbox_rows}
    assert {"api_key.create", "api_key.revoke"}.issubset(actions)


@pytest.mark.asyncio
async def test_api_key_tenant_isolation_and_viewer_block(
    client: AsyncClient,
    auth_headers: dict[str, str],
    db_session: AsyncSession,
) -> None:
    created = (
        await client.post(
            API_KEYS_BASE,
            headers=auth_headers,
            json={"name": "Owner Key", "scopes": ["obs:read"]},
        )
    ).json()
    key_id = created["id"]
    raw_key = created["raw_key"]

    # obs:read 生效
    obs_ok = await client.get("/api/v1/observability/overview", headers={"X-API-Key": raw_key})
    assert obs_ok.status_code == 200

    # 其他用户不能吊销本人的 API Key（404 API_KEY_NOT_FOUND）
    other_user = UserFactory.build(role="user")
    await persist(db_session, other_user)
    other_token, _, _ = create_access_token(str(other_user.id), other_user.role)
    other_del = await client.delete(f"{API_KEYS_BASE}/{key_id}", headers=_bearer(other_token))
    assert other_del.status_code == 404
    assert other_del.json()["error"]["code"] == "API_KEY_NOT_FOUND"

    # viewer 角色不能创建或列举 API Key（403 AUTH_FORBIDDEN）
    viewer = UserFactory.build(role="viewer")
    await persist(db_session, viewer)
    viewer_token, _, _ = create_access_token(str(viewer.id), viewer.role)
    viewer_resp = await client.get(API_KEYS_BASE, headers=_bearer(viewer_token))
    assert viewer_resp.status_code == 403
    assert viewer_resp.json()["error"]["code"] == "AUTH_FORBIDDEN"
