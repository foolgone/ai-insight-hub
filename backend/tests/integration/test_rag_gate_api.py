"""RAG 确定性断言增强 + CI/CD 回归门禁接口端到端集成测试（Phase 6 PR-4）。"""
from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.composition import enqueue
from app.models import QaDataset, QaDatasetItem, QaDatasetVersion, User
from app.services.rag_evaluation_runner import execute_run
from tests.factories import persist

pytestmark = pytest.mark.integration


async def _seed_published_dataset(
    session: AsyncSession,
    user: User,
) -> tuple[QaDataset, QaDatasetVersion]:
    dataset = QaDataset(
        user_id=user.id,
        name=f"gate-ds-{uuid.uuid4().hex[:6]}",
        source_type="conv",
    )
    await persist(session, dataset)
    version = QaDatasetVersion(
        dataset_id=dataset.id,
        version=1,
        status="published",
        item_count=2,
        checksum=f"chk-{uuid.uuid4().hex[:8]}",
    )
    await persist(session, version)
    for idx, query in enumerate(("退款多久到账？", "签收超过7天能退货吗？"), start=1):
        item = QaDatasetItem(
            version_id=version.id,
            item_key=f"Q-{idx:03d}",
            query=query,
            gold_answer="退款一般 1-3 个工作日原路到账。",
            gold_evidence=[],
            split="test",
            item_metadata={"probe_type": "standard"},
        )
        await persist(session, item)
    return dataset, version


@pytest.mark.asyncio
async def test_ci_gate_pure_deterministic_end_to_end_with_api_key(
    client: AsyncClient,
    auth_headers: dict[str, str],
    test_user: User,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 屏蔽真实 Celery 入队（测试内手动调用 execute_run）
    monkeypatch.setattr(enqueue, "enqueue_rag_evaluation", lambda run_id: f"fake-celery-{run_id}")

    _, version = await _seed_published_dataset(db_session, test_user)

    # 1. 创建 CI/CD Scoped API Key（rag:eval + rag:read）和只读 Key（rag:read）
    rw_key = (
        await client.post(
            "/api/v1/api-keys",
            headers=auth_headers,
            json={"name": "CI Gate RW", "scopes": ["rag:read", "rag:eval"]},
        )
    ).json()["raw_key"]
    ro_key = (
        await client.post(
            "/api/v1/api-keys",
            headers=auth_headers,
            json={"name": "CI Gate RO", "scopes": ["rag:read"]},
        )
    ).json()["raw_key"]

    # 2. 纯确定性模式无任何指标/断言时拒绝（400）
    invalid_resp = await client.post(
        "/api/v1/rag/evaluations/gate",
        headers={"X-API-Key": rw_key},
        json={
            "dataset_version_id": str(version.id),
            "execution_mode": "query",
            "adapter": "mock",
            "judge_metrics": [],
        },
    )
    assert invalid_resp.status_code == 400
    assert invalid_resp.json()["error"]["code"] == "RAG_EVALUATION_INVALID"

    # 3. 触发基线 Run（纯确定性 0 LLM 模式：仅 run_assertions）
    base_create = await client.post(
        "/api/v1/rag/evaluations/gate",
        headers={"X-API-Key": rw_key},
        json={
            "dataset_version_id": str(version.id),
            "execution_mode": "query",
            "adapter": "mock",
            "judge_metrics": [],
            "run_assertions": {
                "must_not_contain": ["Traceback", "Internal Server Error"],
                "max_latency_ms": 5000,
                "min_chars": 2,
            },
            "gate_policy": {
                "absolute_floors": {"assertion_pass": 1.0},
            },
        },
    )
    assert base_create.status_code == 202, base_create.text
    base_run_id = base_create.json()["run_id"]
    assert base_create.json()["baseline_run_id"] is None

    # 执行前拉取 gate-report → pending / exit_code=2
    pending_report = await client.get(
        f"/api/v1/rag/evaluations/{base_run_id}/gate-report",
        headers={"X-API-Key": ro_key},
    )
    assert pending_report.status_code == 200
    assert pending_report.json()["verdict"] == "pending"
    assert pending_report.json()["exit_code"] == 2

    # 执行基线 Run
    base_exec = await execute_run(db_session, uuid.UUID(base_run_id))
    assert base_exec["status"] == "completed"

    base_report = await client.get(
        f"/api/v1/rag/evaluations/{base_run_id}/gate-report",
        headers={"X-API-Key": ro_key},
    )
    assert base_report.status_code == 200
    base_report_json = base_report.json()
    assert base_report_json["verdict"] == "pass"
    assert base_report_json["exit_code"] == 0
    assert "✅" in base_report_json["markdown_summary"]

    # 4. 触发回归失败的 Gate Run（不传 baseline_run_id → 自动绑定到基线 Run）
    fail_create = await client.post(
        "/api/v1/rag/evaluations/gate",
        headers={"Authorization": f"Bearer {rw_key}"},
        json={
            "dataset_version_id": str(version.id),
            "execution_mode": "query",
            "adapter": "mock",
            "judge_metrics": [],
            "run_assertions": {
                "must_contain_all": ["绝不可能命中的哨兵词"],
                "max_latency_ms": 5000,
            },
            "gate_policy": {
                "absolute_floors": {"assertion_pass": 1.0},
                "max_relative_drop": {"assertion_pass": 0.05},
                "max_regressed_cases": 0,
            },
        },
    )
    assert fail_create.status_code == 202, fail_create.text
    fail_run_id = fail_create.json()["run_id"]
    assert fail_create.json()["baseline_run_id"] == base_run_id

    fail_exec = await execute_run(db_session, uuid.UUID(fail_run_id))
    assert fail_exec["status"] == "completed"

    fail_report = await client.get(
        f"/api/v1/rag/evaluations/{fail_run_id}/gate-report",
        params={"base_ui_url": "https://bjwplus.dpdns.org:8443"},
        headers={"X-API-Key": ro_key},
    )
    assert fail_report.status_code == 200
    fail_json = fail_report.json()
    assert fail_json["verdict"] == "fail"
    assert fail_json["exit_code"] == 1
    assert fail_json["baseline_run_id"] == base_run_id
    assert len(fail_json["regressed_cases"]) == 2
    assert fail_json["regressed_cases"][0]["detail_url"].startswith(
        f"https://bjwplus.dpdns.org:8443/rag-evaluations/{fail_run_id}/cases/"
    )
    assert "❌" in fail_json["markdown_summary"]

    # 5. 只读 Key 无权触发 POST /gate（403 API_KEY_SCOPE_DENIED）
    ro_denied = await client.post(
        "/api/v1/rag/evaluations/gate",
        headers={"X-API-Key": ro_key},
        json={
            "dataset_version_id": str(version.id),
            "execution_mode": "query",
            "adapter": "mock",
            "judge_metrics": [],
            "run_assertions": {"min_chars": 1},
        },
    )
    assert ro_denied.status_code == 403
    assert ro_denied.json()["error"]["code"] == "API_KEY_SCOPE_DENIED"
