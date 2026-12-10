"""Judge 自检 / 元评测纯函数模块与锚点集单测（Phase 4 阶段 0）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.application.judge_meta_eval import (
    AnchorCase,
    CaseMetricResult,
    check_meta_eval_gates,
    cohens_kappa,
    evaluate_calibration,
    evaluate_perturbations,
    evaluate_stability,
    load_anchor_cases,
    mae,
    pass_fail_agreement,
    render_markdown_report,
)

pytestmark = pytest.mark.unit

ANCHORS_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "rag_judge_golden_anchors_v1.json"


def _metric(
    name: str,
    score: float | None,
    *,
    status: str = "evaluated",
    details: dict | None = None,
) -> CaseMetricResult:
    return CaseMetricResult(
        metric_name=name,
        status=status,
        score=score,
        details=details or {},
    )


def test_golden_anchors_fixture_integrity() -> None:
    cases = load_anchor_cases(ANCHORS_PATH)
    assert len(cases) == 36
    assert sum(1 for c in cases if c.expected_pass) == 14
    assert sum(1 for c in cases if not c.expected_pass) == 22
    assert sum(1 for c in cases if c.perturbation_of is not None) == 17
    assert sum(1 for c in cases if c.stability_subset) >= 10
    for c in cases:
        if c.category == "valid_abstention":
            assert "faithfulness" not in c.expected_score_range


def test_load_anchor_cases_rejects_broken_perturbation_ref(tmp_path: Path) -> None:
    bad_file = tmp_path / "bad_anchors.json"
    bad_file.write_text(
        json.dumps(
            {
                "cases": [
                    {
                        "case_id": "A1",
                        "category": "wrong_number",
                        "query": "q",
                        "answer": "a",
                        "gold_answer": "g",
                        "contexts": ["c"],
                        "expected_pass": False,
                        "perturbation_of": "NON_EXISTENT",
                        "perturbation_type": "wrong_number",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="NON_EXISTENT"):
        load_anchor_cases(bad_file)


def test_basic_statistics_and_kappa_edge_cases() -> None:
    assert pass_fail_agreement([True, False, True, False], [True, False, True, True]) == 0.75
    assert mae([1.0, 0.2, 0.5], [0.9, 0.1, 0.7]) == pytest.approx(0.133333, abs=1e-5)
    assert cohens_kappa([True, True, False, False], [True, True, False, False]) == 1.0
    assert cohens_kappa([True, True], [True, True]) == 1.0
    assert cohens_kappa([True, True], [False, False]) == 0.0


def test_calibration_perturbations_stability_and_gates() -> None:
    cases = [
        AnchorCase(
            case_id="B1",
            category="accurate",
            query="q1",
            answer="a1",
            gold_answer="g1",
            contexts=("ctx1",),
            expected_pass=True,
            expected_score_range={"answer_correctness": (0.9, 1.0)},
            human_target_score={"answer_correctness": 1.0},
            stability_subset=True,
        ),
        AnchorCase(
            case_id="P1",
            category="wrong_number",
            query="q1",
            answer="a1_bad",
            gold_answer="g1",
            contexts=("ctx1",),
            expected_pass=False,
            expected_score_range={"answer_correctness": (0.0, 0.2)},
            human_target_score={"answer_correctness": 0.1},
            perturbation_of="B1",
            perturbation_type="wrong_number",
            expected_signals={"wrong_facts_non_empty": True},
            stability_subset=True,
        ),
    ]
    run1 = {
        "B1": {
            "answer_correctness": _metric("answer_correctness", 0.95, details={"reason": "ok"}),
            "faithfulness": _metric("faithfulness", 1.0),
        },
        "P1": {
            "answer_correctness": _metric(
                "answer_correctness",
                0.1,
                details={"wrong_facts": ["15 天"], "reason": "错数字"},
            ),
            "faithfulness": _metric("faithfulness", 0.0),
        },
    }
    run2 = {
        "B1": {"answer_correctness": _metric("answer_correctness", 0.95)},
        "P1": {"answer_correctness": _metric("answer_correctness", 0.15)},
    }
    run3 = {
        "B1": {"answer_correctness": _metric("answer_correctness", 0.9)},
        "P1": {"answer_correctness": _metric("answer_correctness", 0.1)},
    }

    cal = evaluate_calibration(cases, run1)
    assert cal["metrics"]["answer_correctness"]["pass_fail_agreement"] == 1.0
    assert cal["metrics"]["answer_correctness"]["cohens_kappa"] == 1.0
    assert cal["metrics"]["answer_correctness"]["mae"] == 0.025
    assert cal["metrics"]["answer_correctness"]["in_range_rate"] == 1.0

    pert = evaluate_perturbations(cases, run1)
    assert pert["strict_drop_rate"] == 1.0
    assert pert["min_drop_rate"] == 1.0
    assert pert["signal_detection_rate"] == 1.0

    stab = evaluate_stability([run1, run2, run3])
    assert stab["metrics"]["answer_correctness"]["pass_fail_flip_rate"] == 0.0
    assert stab["metrics"]["answer_correctness"]["mean_stdev"] < 0.05

    gates = check_meta_eval_gates(cal, pert, stab)
    assert gates["overall_passed"] is True

    md = render_markdown_report(
        {
            "generated_at": "2026-12-10",
            "model": "deepseek-flash",
            "anchors_path": "anchors.json",
            "anchor_count": 2,
            "stability_subset_count": 2,
            "stability_repeats": 3,
        },
        [
            {
                "version": "v1.2.5",
                "usage": {"elapsed_seconds": 1.2, "input_tokens": 100, "output_tokens": 50},
                "calibration": cal,
                "perturbations": pert,
                "stability": stab,
                "gates": gates,
            }
        ],
    )
    assert "v1.2.5" in md
    assert "PASS" in md
