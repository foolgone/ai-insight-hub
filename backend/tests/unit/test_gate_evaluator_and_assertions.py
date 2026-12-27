"""确定性断言升级与 CI/CD 回归门禁纯函数判定器单元测试（Phase 6 PR-4）。"""
from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from app.application.blackbox_rules import evaluate_assertions, merge_assertions
from app.application.gate_evaluator import evaluate_gate
from app.schemas.rag_evaluation import (
    JUDGE_METRICS,
    RagAssertionRules,
    RagEvaluationCreate,
    RagGatePolicy,
)

pytestmark = pytest.mark.unit


def test_assertions_latency_length_and_json_schema() -> None:
    # 1. 全通过（含 Markdown 代码块 JSON）
    answer = '```json\n{"answer": "支持7天无理由退货", "citations": ["doc1"]}\n```'
    rules = {
        "must_contain_all": ["7天无理由"],
        "must_not_contain": ["Traceback"],
        "max_latency_ms": 2000,
        "min_chars": 10,
        "max_chars": 200,
        "json_schema": {
            "type": "object",
            "required": ["answer", "citations"],
            "properties": {
                "answer": {"type": "string"},
                "citations": {"type": "array"},
            },
        },
    }
    res = evaluate_assertions(answer, rules, latency_ms=850)
    assert res.status == "evaluated"
    assert res.score == 1.0
    assert res.details["total_rules"] == 6
    assert res.details["passed_rules"] == 6
    assert res.details["failed_rules"] == []

    # 2. 延迟超限 + 缺失耗时
    slow = evaluate_assertions("ok answer", {"max_latency_ms": 500}, latency_ms=800)
    assert slow.score == 0.0
    assert slow.details["failed_rules"][0]["rule"] == "max_latency_ms"

    missing_lat = evaluate_assertions("ok answer", {"max_latency_ms": 500}, latency_ms=None)
    assert missing_lat.score == 0.0
    assert missing_lat.details["failed_rules"][0]["rule"] == "max_latency_ms"

    # 3. 长度上下界
    too_short = evaluate_assertions("hi", {"min_chars": 5})
    assert too_short.score == 0.0
    assert too_short.details["failed_rules"][0]["rule"] == "min_chars"

    too_long = evaluate_assertions("abcdef", {"max_chars": 3})
    assert too_long.score == 0.0
    assert too_long.details["failed_rules"][0]["rule"] == "max_chars"

    # 4. JSON Schema 失败分支（非法 JSON / 缺字段 / 类型错 / 数组长度）
    bad_json = evaluate_assertions("not json", {"json_schema": {"type": "object"}})
    assert bad_json.score == 0.0
    assert bad_json.details["failed_rules"][0]["rule"] == "json_schema"

    missing_req = evaluate_assertions(
        '{"answer": "ok"}',
        {"json_schema": {"type": "object", "required": ["answer", "citations"]}},
    )
    assert missing_req.score == 0.0
    assert "citations" in missing_req.details["failed_rules"][0]["reason"]

    wrong_prop = evaluate_assertions(
        '{"answer": 123}',
        {"json_schema": {"type": "object", "properties": {"answer": {"type": "string"}}}},
    )
    assert wrong_prop.score == 0.0
    assert "answer" in wrong_prop.details["failed_rules"][0]["reason"]

    arr_fail = evaluate_assertions("[1]", {"json_schema": {"type": "array", "minItems": 2}})
    assert arr_fail.score == 0.0


def test_merge_assertions_combines_lists_and_takes_stricter_bounds() -> None:
    run_cfg = {
        "must_not_contain": ["Traceback", "内部错误"],
        "max_latency_ms": 3000,
        "min_chars": 5,
        "max_chars": 500,
        "json_schema": {"type": "object"},
    }
    item_cfg = {
        "must_contain_all": ["7天"],
        "must_not_contain": ["内部错误", "我猜"],
        "max_latency_ms": 1500,
        "min_chars": 12,
        "max_chars": 800,
        "json_schema": {"type": "object", "required": ["answer"]},
    }
    merged = merge_assertions(item_cfg, run_cfg)
    assert merged["must_contain_all"] == ["7天"]
    assert merged["must_not_contain"] == ["Traceback", "内部错误", "我猜"]
    assert merged["max_latency_ms"] == 1500
    assert merged["min_chars"] == 12
    assert merged["max_chars"] == 500
    assert merged["json_schema"] == {"type": "object", "required": ["answer"]}


def test_schema_validation_for_pure_mode_assertions_and_policy() -> None:
    vid = uuid.uuid4()
    # 默认 judge_metrics=None 保持向后兼容
    default_req = RagEvaluationCreate(dataset_version_id=vid, execution_mode="query")
    assert default_req.judge_metrics == list(JUDGE_METRICS)

    # 显式传空列表 judge_metrics=[] 保留为空（纯确定性模式）
    pure_req = RagEvaluationCreate(
        dataset_version_id=vid,
        execution_mode="query",
        judge_metrics=[],
        run_assertions=RagAssertionRules(must_not_contain=["Traceback"], max_latency_ms=3000),
    )
    assert pure_req.judge_metrics == []
    assert pure_req.run_assertions is not None
    assert pure_req.run_assertions.has_any_rule() is True

    # 无效正则与上下界倒置被拒绝
    with pytest.raises(ValidationError):
        RagAssertionRules(regex_match=["[unclosed"])
    with pytest.raises(ValidationError):
        RagAssertionRules(min_chars=100, max_chars=50)

    # 未知门禁指标被拒绝
    with pytest.raises(ValidationError):
        RagGatePolicy(absolute_floors={"unknown_metric": 0.8})
    with pytest.raises(ValidationError):
        RagGatePolicy(max_relative_drop={"faithfulness": 1.5})


def test_evaluate_gate_pending_pass_and_all_failure_rules() -> None:
    # 1. 运行中返回 pending / exit_code=2
    pending = evaluate_gate(
        run_id="run-1",
        dataset_name="cs-v1",
        run_status="running",
        run_aggregate=None,
        total_items=20,
        invalid_items=0,
        failed_items=0,
        gate_policy={"absolute_floors": {"faithfulness": 0.8}},
    )
    assert pending["verdict"] == "pending"
    assert pending["exit_code"] == 2
    assert "⏳" in pending["markdown_summary"]

    # 2. 在容差带内通过（baseline 0.88 -> candidate 0.865，drop=0.015 <= 0.02）
    passed = evaluate_gate(
        run_id="run-2",
        dataset_name="cs-v1",
        run_status="completed",
        run_aggregate={
            "metrics": {
                "faithfulness": {"mean": 0.865},
                "assertion_pass": {"mean": 1.0},
            },
            "judge_cache": {"enabled": True, "hits": 12, "misses": 8, "hit_rate": 0.6},
        },
        total_items=20,
        invalid_items=0,
        failed_items=0,
        gate_policy={
            "absolute_floors": {"faithfulness": 0.80, "assertion_pass": 1.0},
            "max_relative_drop": {"faithfulness": 0.02},
            "max_regressed_cases": 1,
            "max_invalid_rate": 0.05,
            "fail_on_partial": True,
        },
        baseline_run_id="run-base",
        baseline_aggregate={
            "metrics": {
                "faithfulness": {"mean": 0.880},
                "assertion_pass": {"mean": 1.0},
            }
        },
        compare_data={"regressed": []},
    )
    assert passed["verdict"] == "pass"
    assert passed["exit_code"] == 0
    assert passed["reasons"] == []
    assert passed["cache_stats"]["hits"] == 12
    assert "✅" in passed["markdown_summary"]

    # 3. 同时触发 4 条阻断规则（绝对底线 / 相对回归 / 退化题上限 / 健康度）
    failed = evaluate_gate(
        run_id="run-3",
        dataset_name="cs-v1",
        run_status="partial_failed",
        run_aggregate={
            "metrics": {
                "faithfulness": {"mean": 0.72},
                "assertion_pass": {"mean": 0.90},
            }
        },
        total_items=20,
        invalid_items=3,
        failed_items=2,
        gate_policy={
            "absolute_floors": {"assertion_pass": 1.0, "faithfulness": 0.80},
            "max_relative_drop": {"faithfulness": 0.02},
            "max_regressed_cases": 1,
            "max_invalid_rate": 0.05,
            "fail_on_partial": True,
        },
        baseline_run_id="run-base",
        baseline_aggregate={"metrics": {"faithfulness": {"mean": 0.88}}},
        compare_data={
            "regressed": [
                {
                    "dataset_item_id": "item-1",
                    "item_key": "Q-001",
                    "query": "签收第 10 天能无理由退货吗？",
                    "baseline_scores": {"faithfulness": 0.95},
                    "candidate_scores": {"faithfulness": 0.40},
                },
                {
                    "dataset_item_id": "item-2",
                    "item_key": "Q-002",
                    "query": "运费谁承担？",
                    "baseline_scores": {"faithfulness": 0.90},
                    "candidate_scores": {"faithfulness": 0.60},
                },
            ]
        },
        base_ui_url="https://bjwplus.dpdns.org:8443",
    )
    assert failed["verdict"] == "fail"
    assert failed["exit_code"] == 1
    assert len(failed["reasons"]) >= 5
    assert len(failed["regressed_cases"]) == 2
    assert (
        failed["regressed_cases"][0]["detail_url"]
        == "https://bjwplus.dpdns.org:8443/rag-evaluations/run-3/cases/item-1"
    )
    assert "❌" in failed["markdown_summary"]
    assert "Q-001" in failed["markdown_summary"]
    assert "查看诊断" in failed["markdown_summary"]
