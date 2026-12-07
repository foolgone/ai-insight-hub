"""Phase 3B RAG 评测飞轮闭环单元测试（无外部 DB/网络依赖）。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import RagEvaluationInvalidError
from app.models import (
    QaDatasetItem,
    RagCaseReview,
    RagEvaluationResult,
    RagEvaluationRun,
    RagTrace,
    User,
)
from app.services import rag_evaluation_runner as runner
from app.services import rag_evaluation_service as service

pytestmark = pytest.mark.unit


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _user() -> User:
    return User(
        id=uuid.uuid4(),
        email="u@example.com",
        password_hash="x",
        name="U",
        role="admin",
    )


def _item(version_id: uuid.UUID, idx: int) -> QaDatasetItem:
    return QaDatasetItem(
        id=uuid.uuid4(),
        version_id=version_id,
        item_key=f"Q-{idx}",
        query=f"问题 {idx}",
        gold_answer=f"标准答案 {idx}",
        gold_evidence=[],
        split="test",
    )


def _parent_run(
    user_id: uuid.UUID, version_id: uuid.UUID, item_ids: list[uuid.UUID]
) -> RagEvaluationRun:
    return RagEvaluationRun(
        id=uuid.uuid4(),
        user_id=user_id,
        attempt=1,
        retry_scope="all",
        dataset_id=uuid.uuid4(),
        dataset_name="测试集",
        dataset_version_id=version_id,
        execution_mode="query",
        adapter="mock",
        retrieval_config={"top_k": 5, "precision_mode": "at_k", "split": "test"},
        judge_config={"metric_fingerprints": {}},
        config_snapshot={
            "metrics": ["hit_rate"],
            "judge_metrics": ["faithfulness", "answer_correctness"],
            "thresholds": {"faithfulness": 0.85, "answer_correctness": 0.8},
            "tuning": {"top_k": 5, "prompt_template": "strict_grounded"},
        },
        item_selection={"mode": "all", "item_ids": [str(i) for i in item_ids]},
        total_items=len(item_ids),
        status="completed",
        created_at=_now(),
    )


@pytest.mark.asyncio
async def test_resolve_trace_does_not_reuse_parent_for_badcase_rerun(monkeypatch) -> None:
    user = _user()
    version_id = uuid.uuid4()
    item = _item(version_id, 1)
    parent = _parent_run(user.id, version_id, [item.id])

    parent_trace = RagTrace(
        id=uuid.uuid4(),
        user_id=user.id,
        dataset_item_id=item.id,
        adapter="mock",
        mode="query",
        context_source="agent_chat",
        query=item.query,
        answer="旧回答",
        retrieved_contexts=[],
        retrieval_config={"_request_config": dict(parent.retrieval_config)},
        status="success",
    )
    badcase_run = RagEvaluationRun(
        id=uuid.uuid4(),
        user_id=user.id,
        parent_run_id=parent.id,
        attempt=1,
        retry_scope="all",
        dataset_id=parent.dataset_id,
        dataset_name=parent.dataset_name,
        dataset_version_id=version_id,
        execution_mode="query",
        adapter="mock",
        retrieval_config={"top_k": 8, "precision_mode": "at_k", "split": "test"},
        config_snapshot={"tuning": {"top_k": 8, "prompt_template": "concise_cs"}},
        item_selection={"mode": "badcase_rerun", "item_ids": [str(item.id)]},
        total_items=1,
        status="running",
    )
    fresh_trace = RagTrace(
        id=uuid.uuid4(),
        user_id=user.id,
        dataset_item_id=item.id,
        adapter="mock",
        mode="query",
        context_source="agent_chat",
        query=item.query,
        answer="新回答",
        retrieved_contexts=[],
        retrieval_config={},
        status="success",
    )

    get_by_key = AsyncMock(side_effect=[None])
    exec_query = AsyncMock(return_value=fresh_trace)
    monkeypatch.setattr(runner.trace_repo, "get_by_idempotency_key", get_by_key)
    monkeypatch.setattr(runner.rag_execute, "execute_query", exec_query)

    session = SimpleNamespace(flush=AsyncMock())
    resolved, reused = await runner._resolve_trace(
        session,  # type: ignore[arg-type]
        run=badcase_run,
        item=item,
        adapter=object(),
        user=user,
    )
    assert reused is False
    assert resolved.id == fresh_trace.id
    assert resolved.id != parent_trace.id
    exec_query.assert_awaited_once()
    assert get_by_key.await_count == 1
    called_key = get_by_key.await_args_list[0].args[1]
    assert str(badcase_run.id) in called_key

    # 对照：failed_only 重试仍复用父 Trace
    retry_run = RagEvaluationRun(
        id=uuid.uuid4(),
        user_id=user.id,
        parent_run_id=parent.id,
        attempt=2,
        retry_scope="failed_only",
        dataset_id=parent.dataset_id,
        dataset_name=parent.dataset_name,
        dataset_version_id=version_id,
        execution_mode="query",
        adapter="mock",
        retrieval_config=dict(parent.retrieval_config),
        config_snapshot=dict(parent.config_snapshot),
        item_selection={"mode": "failed_only", "item_ids": [str(item.id)]},
        total_items=1,
        status="running",
    )
    get_parent_hit = AsyncMock(return_value=parent_trace)
    exec_never = AsyncMock()
    monkeypatch.setattr(runner.trace_repo, "get_by_idempotency_key", get_parent_hit)
    monkeypatch.setattr(runner.rag_execute, "execute_query", exec_never)
    resolved_retry, reused_retry = await runner._resolve_trace(
        session,  # type: ignore[arg-type]
        run=retry_run,
        item=item,
        adapter=object(),
        user=user,
    )
    assert reused_retry is True
    assert resolved_retry.id == parent_trace.id
    exec_never.assert_not_called()


def test_select_badcase_item_ids_scopes() -> None:
    user = _user()
    version_id = uuid.uuid4()
    i1, i2, i3, i4 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    parent = _parent_run(user.id, version_id, [i1, i2, i3, i4])

    results = [
        # i1: 门禁达标
        RagEvaluationResult(
            run_id=parent.id,
            dataset_item_id=i1,
            metric_name="faithfulness",
            metric_version="v1",
            status="evaluated",
            score=0.95,
        ),
        # i2: 门禁未达标，但人工已改判为 pass
        RagEvaluationResult(
            run_id=parent.id,
            dataset_item_id=i2,
            metric_name="faithfulness",
            metric_version="v1",
            status="evaluated",
            score=0.4,
        ),
        # i3: 门禁未达标，未人工复核
        RagEvaluationResult(
            run_id=parent.id,
            dataset_item_id=i3,
            metric_name="answer_correctness",
            metric_version="v1",
            status="evaluated",
            score=0.5,
        ),
        # i4: 门禁达标，但人工复核标记 fail
        RagEvaluationResult(
            run_id=parent.id,
            dataset_item_id=i4,
            metric_name="faithfulness",
            metric_version="v1",
            status="evaluated",
            score=0.92,
        ),
    ]
    reviews = [
        RagCaseReview(
            run_id=parent.id, dataset_item_id=i2, verdict="pass", root_cause="judge_error"
        ),
        RagCaseReview(run_id=parent.id, dataset_item_id=i4, verdict="fail", root_cause="kb_gap"),
    ]

    assert service.select_badcase_item_ids(parent, results, reviews, scope="gate_failed") == [
        i2,
        i3,
    ]
    assert service.select_badcase_item_ids(parent, results, reviews, scope="review_failed") == [i4]
    assert service.select_badcase_item_ids(parent, results, reviews, scope="both") == [i3, i4]

    with pytest.raises(RagEvaluationInvalidError):
        service.select_badcase_item_ids(
            parent, results, reviews, scope="both", explicit_item_ids=[uuid.uuid4()]
        )


@pytest.mark.asyncio
async def test_calibration_alignment_priority_and_empty_state(monkeypatch) -> None:
    user = _user()
    run_id = uuid.uuid4()
    item_a, item_b = uuid.uuid4(), uuid.uuid4()

    # 空态返回 None
    monkeypatch.setattr(
        service.repo,
        "list_reviews_and_judge_scores_for_calibration",
        AsyncMock(return_value=([], [])),
    )
    empty = await service.get_calibration(object(), user=user)  # type: ignore[arg-type]
    assert empty["total_reviews"] == 0
    assert empty["judge_error_rate"] is None
    assert empty["score_alignment"]["paired_count"] == 0
    assert empty["score_alignment"]["mae"] is None
    assert empty["score_alignment"]["mean_bias"] is None

    # 非空：item_a 优先用 answer_correctness(0.9)，item_b 回退取主指标均值((0.6+0.8)/2=0.7)，严格排除派生指标
    reviews = [
        RagCaseReview(
            run_id=run_id,
            dataset_item_id=item_a,
            verdict="pass",
            root_cause=None,
            human_score=0.8,
        ),
        RagCaseReview(
            run_id=run_id,
            dataset_item_id=item_b,
            verdict="fail",
            root_cause="judge_error",
            human_score=0.5,
        ),
    ]
    results = [
        RagEvaluationResult(
            run_id=run_id,
            dataset_item_id=item_a,
            metric_name="answer_correctness",
            metric_version="v1",
            status="evaluated",
            score=0.9,
        ),
        RagEvaluationResult(
            run_id=run_id,
            dataset_item_id=item_a,
            metric_name="faithfulness",
            metric_version="v1",
            status="evaluated",
            score=0.5,
        ),
        RagEvaluationResult(
            run_id=run_id,
            dataset_item_id=item_a,
            metric_name="faithfulness_strict",
            metric_version="v1",
            status="evaluated",
            score=0.0,
            derived_from_result_id=uuid.uuid4(),
        ),
        RagEvaluationResult(
            run_id=run_id,
            dataset_item_id=item_b,
            metric_name="faithfulness",
            metric_version="v1",
            status="evaluated",
            score=0.6,
        ),
        RagEvaluationResult(
            run_id=run_id,
            dataset_item_id=item_b,
            metric_name="answer_relevancy",
            metric_version="v1",
            status="evaluated",
            score=0.8,
        ),
    ]
    monkeypatch.setattr(
        service.repo,
        "list_reviews_and_judge_scores_for_calibration",
        AsyncMock(return_value=(reviews, results)),
    )
    cal = await service.get_calibration(object(), user=user)  # type: ignore[arg-type]
    assert cal["total_reviews"] == 2
    assert cal["confirmed_reviews"] == 2
    assert cal["judge_error_rate"] == pytest.approx(0.5)
    assert cal["root_cause_counts"]["judge_error"] == 1
    assert cal["root_cause_counts"]["kb_gap"] == 0
    assert cal["score_alignment"]["paired_count"] == 2
    assert cal["score_alignment"]["aligned_metric"] == "answer_correctness_or_judge_mean"
    # diff_a = 0.9 - 0.8 = 0.1; diff_b = 0.7 - 0.5 = 0.2 -> mae=0.15, bias=+0.15
    assert cal["score_alignment"]["mae"] == pytest.approx(0.15)
    assert cal["score_alignment"]["mean_bias"] == pytest.approx(0.15)

    # 指定 faithfulness 单指标：diff_a = 0.5 - 0.8 = -0.3; diff_b = 0.6 - 0.5 = +0.1
    cal_f = await service.get_calibration(
        object(), user=user, metric_name="faithfulness"  # type: ignore[arg-type]
    )
    assert cal_f["score_alignment"]["aligned_metric"] == "faithfulness"
    assert cal_f["score_alignment"]["mae"] == pytest.approx(0.2)
    assert cal_f["score_alignment"]["mean_bias"] == pytest.approx(-0.1)
