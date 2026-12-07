"""Phase 3B RAG 评测飞轮闭环集成测试（真实 PostgreSQL）。"""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.composition import enqueue
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.core.tracing import SpanData, new_span_id, now_utc_naive
from app.models import (
    QaDataset,
    QaDatasetItem,
    QaDatasetVersion,
    RagCaseReview,
    RagEvaluationResult,
    RagEvaluationRun,
    RagTrace,
)
from app.repositories import agent_spans as span_repo
from app.services import rag_evaluation_service as eval_service
from tests.factories import UserFactory, persist

pytestmark = pytest.mark.integration


def _auth_headers(user_id: uuid.UUID, role: str) -> dict[str, str]:
    token = create_access_token({"sub": str(user_id), "role": role})
    return {"Authorization": f"Bearer {token}"}


async def _seed_trace_with_rag(
    db_session: AsyncSession,
    *,
    user_id: uuid.UUID,
    query: str = "退货运费谁承担？",
    answer: str = "质量问题由商家承担运费，无理由退货由买家承担。",
    context_text: str = "商品存在质量问题时退货运费由商家承担，七天无理由退货由买家承担。",
) -> tuple[uuid.UUID, RagTrace]:
    trace_id = uuid.uuid4()
    rag_trace = RagTrace(
        id=uuid.uuid4(),
        user_id=user_id,
        adapter="knowledge_base",
        mode="query",
        context_source="agent_chat",
        query=query,
        answer=answer,
        retrieved_contexts=[
            {
                "document_id": "doc-101",
                "chunk_id": "chunk-22",
                "title": "售后退货政策",
                "content": context_text,
                "score": 0.91,
                "rank": 1,
                "metadata": {"source": "faq"},
            }
        ],
        model_config={},
        retrieval_config={"top_k": 5},
        prompt_snapshot={},
        latency_ms=210,
        status="success",
    )
    await persist(db_session, rag_trace)

    started = now_utc_naive()
    await span_repo.insert_spans_ignore_conflicts(
        db_session,
        [
            SpanData(
                trace_id=trace_id,
                span_id=new_span_id(),
                parent_span_id=None,
                user_id=user_id,
                rag_trace_id=rag_trace.id,
                span_kind="retrieval",
                name="rag.query",
                agent_name="rag_query",
                status="ok",
                started_at=started,
                ended_at=started + timedelta(milliseconds=210),
                duration_ms=210,
                input_payload='{"query":"退货运费谁承担？"}',
                output_payload='{"answer":"质量问题由商家承担运费"}',
                payload_captured=True,
            )
        ],
    )
    await db_session.flush()
    return trace_id, rag_trace


async def _seed_dataset_with_items(
    db_session: AsyncSession,
    *,
    user_id: uuid.UUID,
    published: bool = True,
    queries: list[str] | None = None,
) -> tuple[QaDataset, QaDatasetVersion, list[QaDatasetItem]]:
    qs = queries or ["基础问题 1", "基础问题 2"]
    dataset = QaDataset(user_id=user_id, name=f"飞轮集-{uuid.uuid4().hex[:8]}", source_type="doc")
    await persist(db_session, dataset)
    version = QaDatasetVersion(
        dataset_id=dataset.id,
        version=1,
        status="published" if published else "draft",
        item_count=len(qs),
        checksum="chk-v1" if published else None,
    )
    await persist(db_session, version)
    items: list[QaDatasetItem] = []
    for idx, q in enumerate(qs, start=1):
        item = QaDatasetItem(
            version_id=version.id,
            item_key=f"Q-{idx}",
            query=q,
            gold_answer=f"标准答案 {idx}",
            gold_evidence=[
                {
                    "document_id": f"doc-{idx}",
                    "chunk_id": f"chunk-{idx}",
                    "evidence_text": f"对应参考证据正文内容不少于十个字符 {idx}",
                    "page_number": 1,
                    "metadata": {},
                }
            ],
            split="test",
        )
        await persist(db_session, item)
        items.append(item)
    return dataset, version, items


async def test_promote_trace_to_dataset_item_flow(
    client, auth_headers, test_user, db_session: AsyncSession
) -> None:
    trace_id, rag_trace = await _seed_trace_with_rag(db_session, user_id=test_user.id)
    dataset, pub_version, _ = await _seed_dataset_with_items(
        db_session, user_id=test_user.id, published=True
    )

    # 1. 目标 version 为 published 时严格拒绝
    reject = await client.post(
        f"/api/v1/observability/traces/{trace_id}/promote-dataset-item",
        headers=auth_headers,
        json={"dataset_id": str(dataset.id), "version_id": str(pub_version.id)},
    )
    assert reject.status_code == 409, reject.text

    # 2. 不传 version_id 时自动复制 published 新建草稿，严格映射 query / evidence_text / TRACE-{id}
    first = await client.post(
        f"/api/v1/observability/traces/{trace_id}/promote-dataset-item",
        headers=auth_headers,
        json={
            "dataset_id": str(dataset.id),
            "rag_trace_id": str(rag_trace.id),
            "split": "test",
            "category": "售后运费",
        },
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["created"] is True
    assert body["created_draft_version"] is True
    assert body["version"] == 2
    assert body["item_key"] == f"TRACE-{rag_trace.id}"
    assert body["item_count"] == 3

    saved_item = await db_session.scalar(
        select(QaDatasetItem).where(QaDatasetItem.id == uuid.UUID(body["item_id"]))
    )
    assert saved_item is not None
    assert saved_item.query == rag_trace.query
    assert saved_item.source == "observability_trace"
    assert saved_item.gold_evidence[0]["evidence_text"].startswith("商品存在质量问题时")
    assert saved_item.item_metadata["source_trace_id"] == str(trace_id)

    # 3. 同一 TRACE-* 键重复提交强幂等不重复写入
    repeat = await client.post(
        f"/api/v1/observability/traces/{trace_id}/promote-dataset-item",
        headers=auth_headers,
        json={
            "dataset_id": str(dataset.id),
            "version_id": body["version_id"],
            "rag_trace_id": str(rag_trace.id),
        },
    )
    assert repeat.status_code == 200, repeat.text
    assert repeat.json()["created"] is False
    assert repeat.json()["item_count"] == 3

    # 4. 越权拦截
    other = UserFactory(password_hash=hash_password("secret123"))
    await persist(db_session, other)
    forbidden = await client.post(
        f"/api/v1/observability/traces/{trace_id}/promote-dataset-item",
        headers=_auth_headers(other.id, other.role),
        json={"dataset_id": str(dataset.id)},
    )
    assert forbidden.status_code == 403


async def test_badcase_rerun_trends_and_calibration_apis(
    client, db_session: AsyncSession, monkeypatch
) -> None:
    user_a = UserFactory(password_hash=hash_password("secret123"), role="user")
    user_b = UserFactory(password_hash=hash_password("secret123"), role="user")
    await persist(db_session, user_a)
    await persist(db_session, user_b)
    headers_a = _auth_headers(user_a.id, "user")
    headers_b = _auth_headers(user_b.id, "user")

    dataset, version, items = await _seed_dataset_with_items(
        db_session, user_id=user_a.id, published=True, queries=["Q1", "Q2", "Q3"]
    )
    i1, i2, i3 = items

    # 构造两个全量历史 Run（仅 retrieve 与 query）+ 一个已完成且含 badcase 的 Run
    now = now_utc_naive()
    run_full_1 = RagEvaluationRun(
        user_id=user_a.id,
        attempt=1,
        retry_scope="all",
        dataset_id=dataset.id,
        dataset_name=dataset.name,
        dataset_version_id=version.id,
        execution_mode="query",
        adapter="knowledge_base",
        retrieval_config={"top_k": 5, "retrieval_mode": "hybrid"},
        config_snapshot={
            "metrics": ["hit_rate"],
            "judge_metrics": ["faithfulness", "answer_correctness"],
            "thresholds": {"faithfulness": 0.85, "answer_correctness": 0.8},
            "tuning": {
                "top_k": 5,
                "retrieval_mode": "hybrid",
                "synthesis_mode": "llm",
                "prompt_template": "strict_grounded",
            },
        },
        item_selection={"mode": "all", "item_ids": [str(i1.id), str(i2.id), str(i3.id)]},
        total_items=3,
        evaluated_items=3,
        completed_items=3,
        status="completed",
        aggregate={
            "metrics": {
                "hit_rate": {"mean": 0.67},
                "faithfulness": {"mean": 0.72},
                "answer_correctness": {"mean": 0.74},
            },
            "gate": {"pass_rate": 0.33},
        },
        created_at=now - timedelta(hours=4),
        completed_at=now - timedelta(hours=3, minutes=50),
    )
    run_retrieve = RagEvaluationRun(
        user_id=user_a.id,
        attempt=1,
        retry_scope="all",
        dataset_id=dataset.id,
        dataset_name=dataset.name,
        dataset_version_id=version.id,
        execution_mode="retrieve",
        adapter="mock",
        retrieval_config={"top_k": 3},
        config_snapshot={"metrics": ["hit_rate"], "tuning": {"top_k": 3}},
        item_selection={"mode": "all", "item_ids": [str(i1.id), str(i2.id), str(i3.id)]},
        total_items=3,
        evaluated_items=2,
        failed_items=1,
        completed_items=2,
        status="partial_failed",
        aggregate={"metrics": {"hit_rate": {"mean": 0.5}}},
        created_at=now - timedelta(hours=3),
    )
    await persist(db_session, run_full_1)
    await persist(db_session, run_retrieve)

    # 给 run_full_1 写入 3 条结果 + 派生指标 + 人工复核：
    # i1 达标（0.95）；i2 未达标（0.40）+ 失败复核；i3 未达标（0.65）+ 执行失败在 retrieve_run
    await persist(
        db_session,
        RagEvaluationResult(
            run_id=run_full_1.id,
            dataset_item_id=i1.id,
            metric_name="answer_correctness",
            metric_version="v1",
            status="evaluated",
            score=0.95,
        ),
    )
    base_f_i2 = RagEvaluationResult(
        run_id=run_full_1.id,
        dataset_item_id=i2.id,
        metric_name="faithfulness",
        metric_version="v1",
        status="evaluated",
        score=0.40,
    )
    await persist(db_session, base_f_i2)
    await persist(
        db_session,
        RagEvaluationResult(
            run_id=run_full_1.id,
            dataset_item_id=i2.id,
            metric_name="answer_correctness",
            metric_version="v1",
            status="evaluated",
            score=0.50,
        ),
    )
    await persist(
        db_session,
        RagEvaluationResult(
            run_id=run_full_1.id,
            dataset_item_id=i2.id,
            metric_name="faithfulness_strict",
            metric_version="v1",
            status="evaluated",
            score=0.0,
            derived_from_result_id=base_f_i2.id,
        ),
    )
    await persist(
        db_session,
        RagEvaluationResult(
            run_id=run_full_1.id,
            dataset_item_id=i3.id,
            metric_name="answer_correctness",
            metric_version="v1",
            status="evaluated",
            score=0.65,
        ),
    )
    await persist(
        db_session,
        RagEvaluationResult(
            run_id=run_retrieve.id,
            dataset_item_id=i3.id,
            metric_name="hit_rate",
            metric_version="v1",
            status="failed",
            error_message="boom",
        ),
    )
    await persist(
        db_session,
        RagCaseReview(
            run_id=run_full_1.id,
            dataset_item_id=i1.id,
            verdict="pass",
            human_score=0.90,
        ),
    )
    await persist(
        db_session,
        RagCaseReview(
            run_id=run_full_1.id,
            dataset_item_id=i2.id,
            verdict="fail",
            root_cause="judge_error",
            human_score=0.70,
        ),
    )
    await db_session.flush()

    # 记录 dispatch 调用，验证统一经过 enqueue.commit_and_dispatch
    dispatched: list[str] = []
    monkeypatch.setattr(
        enqueue,
        "enqueue_rag_evaluation",
        lambda rid: dispatched.append(rid) or f"celery-{len(dispatched)}",
    )

    # 1. retrieve 模式不触发 BYOK 守门（即使开启 LLM_CREDENTIAL_REQUIRED）
    prev_required = settings.LLM_CREDENTIAL_REQUIRED
    monkeypatch.setattr(settings, "LLM_CREDENTIAL_REQUIRED", True)
    try:
        ret_rerun = await client.post(
            f"/api/v1/rag/evaluations/{run_retrieve.id}/rerun-badcases",
            headers=headers_a,
            json={"scope": "gate_failed", "top_k": 8},
        )
        assert ret_rerun.status_code == 202, ret_rerun.text
        ret_child_id = uuid.UUID(ret_rerun.json()["run_id"])
        assert str(ret_child_id) in dispatched

        # query 模式在无凭证时必须触发 428 BYOK 守门
        blocked = await client.post(
            f"/api/v1/rag/evaluations/{run_full_1.id}/rerun-badcases",
            headers=headers_a,
            json={"scope": "both"},
        )
        assert blocked.status_code == 428, blocked.text

        # 允许同一 retrieve Run 继续创建第二次不同参数 badcase rerun，且不阻塞原有 failed_only retry_run
        ret_rerun_2 = await client.post(
            f"/api/v1/rag/evaluations/{run_retrieve.id}/rerun-badcases",
            headers=headers_a,
            json={"scope": "gate_failed", "top_k": 10},
        )
        assert ret_rerun_2.status_code == 202, ret_rerun_2.text

        retry_orig = await client.post(
            f"/api/v1/rag/evaluations/{run_retrieve.id}/retry",
            headers=headers_a,
        )
        assert retry_orig.status_code == 202, retry_orig.text
    finally:
        monkeypatch.setattr(settings, "LLM_CREDENTIAL_REQUIRED", prev_required)

    # 2. 关闭 BYOK 强制校验后，对 query Run 连续发起可调参 rerun-badcases
    monkeypatch.setattr(settings, "LLM_CREDENTIAL_REQUIRED", False)
    q_rerun = await client.post(
        f"/api/v1/rag/evaluations/{run_full_1.id}/rerun-badcases",
        headers=headers_a,
        json={
            "scope": "both",
            "top_k": 12,
            "hybrid_alpha": 0.75,
            "prompt_template": "concise_cs",
        },
    )
    assert q_rerun.status_code == 202, q_rerun.text
    child_run = await db_session.get(RagEvaluationRun, uuid.UUID(q_rerun.json()["run_id"]))
    assert child_run is not None
    assert child_run.parent_run_id == run_full_1.id
    assert child_run.retry_scope == "all"
    assert child_run.item_selection["mode"] == "badcase_rerun"
    assert set(child_run.item_selection["item_ids"]) == {str(i2.id), str(i3.id)}
    assert child_run.config_snapshot["tuning"]["top_k"] == 12
    assert child_run.config_snapshot["tuning"]["prompt_template"] == "concise_cs"

    # 无命中 Badcase 时抛 400
    empty_badcase = await client.post(
        f"/api/v1/rag/evaluations/{run_retrieve.id}/rerun-badcases",
        headers=headers_a,
        json={"scope": "review_failed"},
    )
    assert empty_badcase.status_code == 400

    # 让 child_run 完成以便测试 trends 过滤与展示
    child_run.status = "completed"
    child_run.aggregate = {
        "metrics": {
            "faithfulness": {"mean": 0.90},
            "answer_correctness": {"mean": 0.88},
        },
        "gate": {"pass_rate": 1.0},
    }
    child_run.completed_at = now
    await db_session.flush()

    # 3. Trends 默认仅包含全量 Run（过滤 badcase_rerun）；include_subset_runs=true 包含它
    tr_default = await client.get(
        f"/api/v1/rag/evaluations/trends?dataset_id={dataset.id}",
        headers=headers_a,
    )
    assert tr_default.status_code == 200, tr_default.text
    tr_items = tr_default.json()["items"]
    assert [row["run_id"] for row in tr_items] == [str(run_full_1.id), str(run_retrieve.id)]
    assert all(row["selection_mode"] == "all" for row in tr_items)

    tr_with_sub = await client.get(
        f"/api/v1/rag/evaluations/trends?dataset_id={dataset.id}&include_subset_runs=true",
        headers=headers_a,
    )
    assert tr_with_sub.status_code == 200
    assert str(child_run.id) in [row["run_id"] for row in tr_with_sub.json()["items"]]

    # 其他用户隔离
    tr_other = await client.get(
        f"/api/v1/rag/evaluations/trends?dataset_id={dataset.id}",
        headers=headers_b,
    )
    assert tr_other.status_code == 200
    assert tr_other.json()["items"] == []

    # 4. Calibration 验证单指标对齐（i1: 0.95 vs 0.90 -> +0.05; i2: 0.50 vs 0.70 -> -0.20）
    cal_resp = await client.get(
        f"/api/v1/rag/evaluations/calibration?dataset_id={dataset.id}",
        headers=headers_a,
    )
    assert cal_resp.status_code == 200, cal_resp.text
    cal = cal_resp.json()
    assert cal["total_reviews"] == 2
    assert cal["confirmed_reviews"] == 2
    assert cal["judge_error_rate"] == pytest.approx(0.5)
    assert cal["root_cause_counts"]["judge_error"] == 1
    assert cal["score_alignment"]["paired_count"] == 2
    assert cal["score_alignment"]["aligned_metric"] == "answer_correctness"
    assert cal["score_alignment"]["mae"] == pytest.approx(0.125)
    assert cal["score_alignment"]["mean_bias"] == pytest.approx(-0.075)

    # 非 admin 隔离他人复核
    cal_other = await client.get("/api/v1/rag/evaluations/calibration", headers=headers_b)
    assert cal_other.status_code == 200
    assert cal_other.json()["total_reviews"] == 0
    assert cal_other.json()["score_alignment"]["mae"] is None

    # 防 Lint 验证 eval_service 仍在导入作用域内（校验 helper 导出）
    assert hasattr(eval_service, "rerun_badcases")
