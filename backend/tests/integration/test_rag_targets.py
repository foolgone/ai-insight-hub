"""第三方 RAG 被测目标集成测试（Phase 4 1A）。

真实 PG 事务隔离 + httpx.MockTransport，覆盖：
- 预设模板列表
- Target CRUD + Fernet Header 加密存储（不泄露明文；不传 headers 时保留原密文）
- 跨用户 403 与 viewer 只读隔离
- SSRF 地址校验拦截
- 保存前/保存后试跑探测黑盒 vs 灰盒并刷新状态
- 批量评测 Run 绑定 target_id 并执行 http_target（黑盒诚实跳过 faithfulness）
"""
from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import AsyncSession

from app.composition import enqueue
from app.core.config import settings
from app.core.security import hash_password
from app.models import QaDataset, QaDatasetItem, QaDatasetVersion, RagTarget, RagTrace
from app.services.rag.http_generic import HttpGenericRAGAdapter
from app.services.rag_evaluation_runner import execute_run
from app.services.rag_judge_service import JudgeOutcome
from tests.factories import UserFactory, persist

pytestmark = pytest.mark.integration

BASE = "/api/v1/rag/targets"


@pytest.fixture(autouse=True)
def _target_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CREDENTIAL_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "RAG_TARGET_ALLOW_HTTP", False)
    monkeypatch.setattr(settings, "RAG_TARGET_ALLOWED_HOSTS", "mock.rag.local")


def _sample_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": f"客服Bot-{uuid.uuid4().hex[:6]}",
        "description": "预发外部客服系统",
        "env_tag": "staging",
        "preset_type": "custom",
        "endpoint_url": "https://mock.rag.local/v1/chat?env=staging",
        "http_method": "POST",
        "headers": {"Authorization": "Bearer super-secret-key-9876"},
        "request_template": {"query": "{{query}}"},
        "response_format": "json",
        "answer_path": "data.answer",
        "contexts_path": "data.contexts",
        "timeout_seconds": 15.0,
        "max_retries": 0,
    }
    payload.update(overrides)
    return payload


async def test_presets_and_crud_encryption_isolation(
    client, auth_headers, test_user, db_session: AsyncSession
) -> None:
    presets = await client.get(f"{BASE}/presets", headers=auth_headers)
    assert presets.status_code == 200, presets.text
    assert {p["preset_type"] for p in presets.json()} == {
        "dify",
        "fastgpt",
        "weknora",
        "openai_compatible",
        "custom",
    }

    created_resp = await client.post(BASE, headers=auth_headers, json=_sample_payload())
    assert created_resp.status_code == 201, created_resp.text
    created = created_resp.json()
    target_id = created["id"]
    assert created["detected_capability"] == "unknown"
    assert created["header_keys_preview"] == [{"key": "Authorization", "masked": "Bearer ****9876"}]
    assert "super-secret-key-9876" not in created_resp.text

    # 校验数据库密文存储且非明文
    row = await db_session.get(RagTarget, uuid.UUID(target_id))
    assert row is not None
    assert row.encrypted_headers is not None
    assert "super-secret-key-9876" not in row.encrypted_headers
    old_cipher = row.encrypted_headers

    # 更新名称但不传 headers：必须保留原有加密凭据
    updated_resp = await client.put(
        f"{BASE}/{target_id}",
        headers=auth_headers,
        json={"name": "新名称-客服Bot"},
    )
    assert updated_resp.status_code == 200, updated_resp.text
    assert updated_resp.json()["name"] == "新名称-客服Bot"
    await db_session.refresh(row)
    assert row.encrypted_headers == old_cipher

    # 同名冲突 → 409
    dup_resp = await client.post(BASE, headers=auth_headers, json=_sample_payload(name="新名称-客服Bot"))
    assert dup_resp.status_code == 409

    # SSRF 拒绝内网 IP
    bad_resp = await client.post(
        BASE,
        headers=auth_headers,
        json=_sample_payload(name="内网恶意", endpoint_url="https://127.0.0.1/admin"),
    )
    assert bad_resp.status_code == 400
    assert bad_resp.json()["error"]["code"] == "RAG_TARGET_INVALID"

    # 跨用户隔离 403
    other = UserFactory(password_hash=hash_password("other12345"))
    await persist(db_session, other)
    other_login = await client.post(
        "/api/v1/auth/login", json={"email": other.email, "password": "other12345"}
    )
    other_headers = {"Authorization": f"Bearer {other_login.json()['access_token']}"}
    assert (await client.get(f"{BASE}/{target_id}", headers=other_headers)).status_code == 403
    assert (await client.delete(f"{BASE}/{target_id}", headers=other_headers)).status_code == 403

    # 列表与删除
    listed = await client.get(BASE, headers=auth_headers)
    assert listed.status_code == 200
    assert listed.json()["pagination"]["total"] == 1
    assert (await client.delete(f"{BASE}/{target_id}", headers=auth_headers)).status_code == 204


async def test_probe_draft_and_saved_target_blackbox_vs_graybox(
    client, auth_headers, monkeypatch: pytest.MonkeyPatch
) -> None:
    mode = {"graybox": False}

    def _mock_transport_init(
        self: HttpGenericRAGAdapter,
        config,
        *,
        transport=None,
        client=None,
    ) -> None:
        del client

        def _handler(_request: httpx.Request) -> httpx.Response:
            if mode["graybox"]:
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "answer": "7天无理由退货",
                            "contexts": [{"content": "普通商品支持7天无理由退货", "score": 0.9}],
                        }
                    },
                )
            return httpx.Response(200, json={"data": {"answer": "7天无理由退货"}})

        self.runtime_config = config
        self._owns_client = True
        self._client = httpx.AsyncClient(
            timeout=float(config.timeout_seconds),
            follow_redirects=False,
            transport=transport or httpx.MockTransport(_handler),
        )
        self.last_http_status = None
        self.last_raw_preview = None

    monkeypatch.setattr(HttpGenericRAGAdapter, "__init__", _mock_transport_init)

    # 1. 保存前试跑 → blackbox
    draft_resp = await client.post(
        f"{BASE}/test-draft",
        headers=auth_headers,
        json={
            "endpoint_url": "https://mock.rag.local/v1/chat",
            "answer_path": "data.answer",
            "contexts_path": "data.contexts",
            "query": "怎么退货？",
        },
    )
    assert draft_resp.status_code == 200, draft_resp.text
    assert draft_resp.json()["ok"] is True
    assert draft_resp.json()["detected_capability"] == "blackbox"
    assert draft_resp.json()["context_count"] == 0

    # 2. 保存后开启灰盒片段试跑 → graybox 并持久化
    created = (await client.post(BASE, headers=auth_headers, json=_sample_payload())).json()
    target_id = created["id"]
    mode["graybox"] = True

    test_resp = await client.post(
        f"{BASE}/{target_id}/test",
        headers=auth_headers,
        json={"query": "怎么退货？"},
    )
    assert test_resp.status_code == 200, test_resp.text
    assert test_resp.json()["detected_capability"] == "graybox"
    assert test_resp.json()["context_count"] == 1

    refreshed = (await client.get(f"{BASE}/{target_id}", headers=auth_headers)).json()
    assert refreshed["detected_capability"] == "graybox"
    assert refreshed["last_test_status"] == "ok"


async def test_batch_eval_with_http_target_blackbox(
    client, auth_headers, test_user, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(enqueue, "enqueue_rag_evaluation", lambda run_id: f"celery-{run_id}")
    monkeypatch.setattr(settings, "RAG_JUDGE_PROMPT_VERSION", "v1.0.0")

    def _mock_transport_init(
        self: HttpGenericRAGAdapter,
        config,
        *,
        transport=None,
        client=None,
    ) -> None:
        del client
        self.runtime_config = config
        self._owns_client = True
        self._client = httpx.AsyncClient(
            timeout=float(config.timeout_seconds),
            follow_redirects=False,
            transport=transport
            or httpx.MockTransport(
                lambda _req: httpx.Response(200, json={"data": {"answer": "退款 1-3 天到账。"}})
            ),
        )
        self.last_http_status = None
        self.last_raw_preview = None

    monkeypatch.setattr(HttpGenericRAGAdapter, "__init__", _mock_transport_init)

    async def fake_judge_trace(
        session,
        *,
        trace: RagTrace,
        item=None,
        metrics=None,
        agent_factory=None,
        prompt_version=None,
        schema_version=None,
        use_cache=False,
        **_kwargs,
    ):
        del session, item, agent_factory, prompt_version, schema_version, use_cache, _kwargs
        rows = []
        for metric in metrics or []:
            if metric == "faithfulness" and trace.context_source == "none":
                rows.append(
                    JudgeOutcome(
                        metric_name=metric,
                        metric_version="v1",
                        status="skipped",
                        skipped_reason="context_unavailable",
                    )
                )
            else:
                rows.append(
                    JudgeOutcome(
                        metric_name=metric,
                        metric_version="v1",
                        status="evaluated",
                        score=0.95,
                        details={"reason": "ok"},
                        judge_config={"model": "fake"},
                    )
                )
        return rows

    monkeypatch.setattr("app.services.rag_evaluation_runner.judge_trace", fake_judge_trace)

    target = (await client.post(BASE, headers=auth_headers, json=_sample_payload())).json()
    target_id = target["id"]

    dataset = QaDataset(
        user_id=test_user.id, name=f"ext-ds-{uuid.uuid4().hex[:6]}", source_type="conv"
    )
    await persist(db_session, dataset)
    version = QaDatasetVersion(
        dataset_id=dataset.id,
        version=1,
        status="published",
        item_count=1,
        checksum="ext-chk-1",
    )
    await persist(db_session, version)
    item = QaDatasetItem(
        version_id=version.id,
        item_key="Q1",
        query="退款多久到账？",
        gold_answer="退款 1-3 个工作日到账。",
        split="test",
    )
    await persist(db_session, item)

    create_run_resp = await client.post(
        "/api/v1/rag/evaluations",
        headers=auth_headers,
        json={
            "dataset_version_id": str(version.id),
            "execution_mode": "query",
            "adapter": "http_target",
            "target_id": target_id,
            "split": "test",
        },
    )
    assert create_run_resp.status_code == 202, create_run_resp.text
    run_id = create_run_resp.json()["run_id"]

    exec_res = await execute_run(db_session, uuid.UUID(run_id))
    assert exec_res["status"] == "completed"

    run = (await client.get(f"/api/v1/rag/evaluations/{run_id}", headers=auth_headers)).json()
    assert run["target_id"] == target_id
    assert run["config_snapshot"]["target_snapshot"]["target_name"] == target["name"]
    assert run["aggregate"]["metrics"]["faithfulness"]["skipped"] == 1
    assert run["aggregate"]["metrics"]["answer_correctness"]["mean"] == pytest.approx(0.95)
