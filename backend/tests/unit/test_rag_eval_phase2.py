"""RAG 评测 Phase 2：Pass/Fail 验收门禁阈值与聚合规则单测。"""
from __future__ import annotations

import uuid

import pytest

from app.models import RagEvaluationResult, RagEvaluationRun
from app.schemas.rag_evaluation import RagCaseReviewUpsert, RagEvaluationCreate
from app.services.rag_evaluation_service import build_aggregate

pytestmark = pytest.mark.unit


def _run(*, thresholds: dict[str, float]) -> RagEvaluationRun:
    return RagEvaluationRun(
        id=uuid.uuid4(),
        dataset_name="gate-ds",
        dataset_version_id=uuid.uuid4(),
        execution_mode="query",
        adapter="mock",
        retrieval_config={"top_k": 5, "precision_mode": "at_k"},
        config_snapshot={
            "metrics": ["hit_rate"],
            "judge_metrics": ["faithfulness"],
            "thresholds": thresholds,
            "dataset_source_type": "doc",
        },
        total_items=3,
        completed_items=3,
        evaluated_items=2,
        invalid_items=1,
        failed_items=0,
        skipped_items=0,
    )


def _row(
    item_id: uuid.UUID,
    metric: str,
    status: str,
    score: float | None,
    *,
    invalid_reason: str | None = None,
) -> RagEvaluationResult:
    return RagEvaluationResult(
        run_id=uuid.uuid4(),
        dataset_item_id=item_id,
        metric_name=metric,
        metric_version="v1",
        status=status,
        score=score,
        invalid_reason=invalid_reason,
        details={},
    )


def test_thresholds_validation() -> None:
    ok = RagEvaluationCreate(
        dataset_version_id=uuid.uuid4(),
        execution_mode="query",
        thresholds={"faithfulness": 0.9, "hit_rate": 0.8},
    )
    assert ok.thresholds == {"faithfulness": 0.9, "hit_rate": 0.8}

    with pytest.raises(ValueError, match="未知门禁指标"):
        RagEvaluationCreate(
            dataset_version_id=uuid.uuid4(),
            execution_mode="query",
            thresholds={"unknown_metric": 0.8},
        )

    with pytest.raises(ValueError, match="0.0–1.0"):
        RagEvaluationCreate(
            dataset_version_id=uuid.uuid4(),
            execution_mode="query",
            thresholds={"faithfulness": 1.2},
        )


def test_case_review_upsert_validation() -> None:
    review = RagCaseReviewUpsert(
        verdict="fail",
        root_cause="retrieval_miss",
        human_score=0.4,
        note="未召回核心退款条款",
    )
    assert review.verdict == "fail"
    assert review.root_cause == "retrieval_miss"

    with pytest.raises(ValueError):
        RagCaseReviewUpsert(verdict="fail", human_score=1.5)


def test_build_aggregate_computes_metric_and_case_gate() -> None:
    run = _run(thresholds={"faithfulness": 0.85, "hit_rate": 0.85})
    item1, item2, item3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    rows = [
        # item1: 全部达标 -> pass
        _row(item1, "faithfulness", "evaluated", 0.92),
        _row(item1, "hit_rate", "evaluated", 1.0),
        # item2: faithfulness 低于阈值 -> fail
        _row(item2, "faithfulness", "evaluated", 0.60),
        _row(item2, "hit_rate", "evaluated", 1.0),
        # item3: invalid 指标 -> fail
        _row(item3, "faithfulness", "invalid", None, invalid_reason="contract_violation"),
        _row(item3, "hit_rate", "evaluated", 1.0),
    ]

    aggregate = build_aggregate(run, rows, unprocessed_items=0)
    faith = aggregate["metrics"]["faithfulness"]
    assert faith["threshold"] == pytest.approx(0.85)
    assert faith["passed"] == 1
    assert faith["pass_rate"] == pytest.approx(0.5)

    hit = aggregate["metrics"]["hit_rate"]
    assert hit["threshold"] == pytest.approx(0.85)
    assert hit["passed"] == 3
    assert hit["pass_rate"] == pytest.approx(1.0)

    gate = aggregate["gate"]
    assert gate["passed_cases"] == 1
    assert gate["failed_cases"] == 2
    assert gate["evaluated_cases"] == 3
    assert gate["pass_rate"] == pytest.approx(1 / 3, rel=1e-4)
