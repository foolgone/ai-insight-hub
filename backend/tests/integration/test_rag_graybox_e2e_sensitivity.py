"""Phase 4 阶段 3 集成测试：外部 HTTP 灰盒端到端（宽松证据匹配 + 外源 Faithfulness 解锁 + 根因矩阵 + Compare）。"""
from __future__ import annotations

import json
import uuid

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import AsyncSession

from app.composition import enqueue
from app.core.config import settings
from app.models import QaDataset, QaDatasetItem, QaDatasetVersion, RagTrace
from app.services.rag.http_generic import HttpGenericRAGAdapter
from app.services.rag_evaluation_runner import execute_run
from app.services.rag_judge_service import JudgeOutcome
from tests.factories import persist

pytestmark = pytest.mark.integration

TARGETS_BASE = "/api/v1/rag/targets"
EVAL_BASE = "/api/v1/rag/evaluations"


async def test_graybox_http_target_e2e_evidence_match_and_root_cause_matrix(
    client, auth_headers, test_user, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(enqueue, "enqueue_rag_evaluation", lambda run_id: f"celery-{run_id}")
    monkeypatch.setattr(settings, "RAG_JUDGE_PROMPT_VERSION", "v1.0.0")
    monkeypatch.setattr(settings, "CREDENTIAL_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "RAG_TARGET_ALLOW_HTTP", False)
    monkeypatch.setattr(settings, "RAG_TARGET_ALLOWED_HOSTS", "mock.rag.local")

    mode_state = {"version": "v1"}

    def _handler(request: httpx.Request) -> httpx.Response:
        q = str(json.loads(request.content.decode("utf-8")).get("query") or "")
        if "多久可以退货" in q:
            if mode_state["version"] == "v1":
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "answer": "支持30天无条件退货。",
                            "contexts": [
                                {
                                    "content": "【售后SOP v3】商品签收后7天内可申请七天无理由退货。（SOP-01）",
                                    "score": 0.94,
                                }
                            ],
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "data": {
                        "answer": "商品签收后7天内可申请七天无理由退货。",
                        "contexts": [
                            {
                                "content": "【售后SOP v4】商品签收后7天内可申请七天无理由退货。",
                                "score": 0.97,
                            }
                        ],
                    }
                },
            )
        return httpx.Response(
            200,
            json={
                "data": {
                    "answer": "仅退货即可，无需其他条件。",
                    "contexts": [
                        {"content": "【杂项1】双十一活动规则", "score": 0.8},
                        {"content": "【杂项2】积分规则", "score": 0.7},
                        {"content": "【服饰细则】衣服退货要求未洗涤且吊牌完整。", "score": 0.6},
                    ],
                }
            },
        )

    def _mock_transport_init(
        self: HttpGenericRAGAdapter, config, *, transport=None, client=None
    ) -> None:
        del client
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

    async def fake_judge_trace(
        session,
        *,
        trace: RagTrace,
        item: QaDatasetItem | None = None,
        metrics=None,
        agent_factory=None,
        prompt_version=None,
        schema_version=None,
        use_cache=False,
        **_kwargs,
    ):
        del session, item, agent_factory, prompt_version, schema_version, use_cache, _kwargs
        assert trace.context_source == "external_http"
        ans = (trace.answer or "").strip()
        rows = []
        for metric in metrics or []:
            if metric == "faithfulness":
                score = 0.1 if "30天" in ans else 0.95
            elif metric == "answer_correctness":
                score = 0.1 if ("30天" in ans or "无需其他条件" in ans) else 0.98
            else:
                score = 0.9
            rows.append(
                JudgeOutcome(
                    metric_name=metric,
                    metric_version="v1",
                    status="evaluated",
                    score=score,
                    details={"reason": "ok"},
                    judge_config={"model": "fake"},
                )
            )
        return rows

    monkeypatch.setattr("app.services.rag_evaluation_runner.judge_trace", fake_judge_trace)

    target = (
        await client.post(
            TARGETS_BASE,
            headers=auth_headers,
            json={
                "name": f"灰盒外接Bot-{uuid.uuid4().hex[:6]}",
                "env_tag": "staging",
                "preset_type": "custom",
                "endpoint_url": "https://mock.rag.local/v1/chat",
                "http_method": "POST",
                "request_template": {"query": "{{query}}"},
                "response_format": "json",
                "answer_path": "data.answer",
                "contexts_path": "data.contexts",
            },
        )
    ).json()

    dataset = QaDataset(
        user_id=test_user.id, name=f"gb-ds-{uuid.uuid4().hex[:6]}", source_type="conv"
    )
    await persist(db_session, dataset)
    version = QaDatasetVersion(
        dataset_id=dataset.id, version=1, status="published", item_count=2, checksum="gb-chk-1"
    )
    await persist(db_session, version)
    item1 = QaDatasetItem(
        version_id=version.id,
        item_key="GB-1",
        query="商品签收后多久可以退货？",
        gold_answer="商品签收后7天内可申请七天无理由退货。",
        gold_evidence=[{"evidence_text": "商品签收后7天内可申请七天无理由退货"}],
        split="test",
    )
    item2 = QaDatasetItem(
        version_id=version.id,
        item_key="GB-2",
        query="衣服退货有什么条件？",
        gold_answer="衣服退货要求未洗涤且吊牌完整。",
        gold_evidence=[{"evidence_text": "衣服退货要求未洗涤且吊牌完整"}],
        split="test",
    )
    await persist(db_session, item1, item2)

    # 运行 v1：top_k=2，启用 substring 证据匹配
    # -> GB-1 命中 noisy chunk (context_hallucination)，GB-2 rank 3 被截断 (ranking_truncation)
    r1 = (
        await client.post(
            EVAL_BASE,
            headers=auth_headers,
            json={
                "dataset_version_id": str(version.id),
                "execution_mode": "query",
                "adapter": "http_target",
                "target_id": target["id"],
                "split": "test",
                "top_k": 2,
                "include_retrieval_metrics": True,
                "evidence_match_mode": "substring",
            },
        )
    ).json()
    res1 = await execute_run(db_session, uuid.UUID(r1["run_id"]))
    assert res1["status"] == "completed"

    detail1 = (await client.get(f"{EVAL_BASE}/{r1['run_id']}", headers=auth_headers)).json()
    agg1 = detail1["aggregate"]
    assert agg1["epistemic_boundary"]["mode"] == "graybox"
    # external_http 不再跳过 faithfulness，且 hit_rate=0.5 (GB-1 命中 noisy chunk, GB-2 rank 3 被 k=2 截断)
    assert agg1["metrics"]["faithfulness"]["evaluated"] == 2
    assert agg1["metrics"]["hit_rate"]["mean"] == pytest.approx(0.5)
    assert agg1["metrics"]["context_recall"]["mean"] == pytest.approx(1.0)
    assert agg1["auto_root_cause_distribution"]["context_hallucination"] == 1
    assert agg1["auto_root_cause_distribution"]["ranking_truncation"] == 1

    plan1 = (
        await client.get(
            f"{EVAL_BASE}/{r1['run_id']}/remediation-plan?format=json", headers=auth_headers
        )
    ).json()
    assert plan1["summary"]["prompt_and_abstention_fixes_count"] == 1
    assert plan1["summary"]["retrieval_and_chunking_fixes_count"] == 1

    # 切换 v2 整改后重测并与 v1 对比
    mode_state["version"] = "v2"
    r2 = (
        await client.post(
            EVAL_BASE,
            headers=auth_headers,
            json={
                "dataset_version_id": str(version.id),
                "execution_mode": "query",
                "adapter": "http_target",
                "target_id": target["id"],
                "split": "test",
                "top_k": 5,
                "include_retrieval_metrics": True,
                "evidence_match_mode": "substring",
            },
        )
    ).json()
    res2 = await execute_run(db_session, uuid.UUID(r2["run_id"]))
    assert res2["status"] == "completed"

    cmp = (
        await client.get(
            f"{EVAL_BASE}/compare?baseline_run_id={r1['run_id']}&candidate_run_id={r2['run_id']}",
            headers=auth_headers,
        )
    ).json()
    assert cmp["summary"]["fixed_count"] >= 1
    assert {row["item_key"] for row in cmp["fixed"]} >= {"GB-1"}
