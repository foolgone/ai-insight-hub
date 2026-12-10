"""Phase 4 1B 纯领域规则单元测试：探针元数据、确定性断言、症状初判、结论边界、拒答隔离、整改清单与对比。"""
from __future__ import annotations

import pytest
from fastapi.routing import APIRoute

from app.api.v1 import rag_evaluations
from app.application.blackbox_rules import (
    METRIC_ASSERTION_PASS,
    SKIP_NO_ASSERTIONS,
    SYMPTOM_TAGS,
    build_abstention_stats,
    build_epistemic_boundary,
    build_longitudinal_compare,
    build_probe_breakdown,
    build_remediation_plan,
    classify_blackbox_symptom,
    evaluate_assertions,
    looks_like_abstention,
    render_remediation_csv,
    render_remediation_markdown,
)
from app.schemas.qa_dataset import (
    EXPECTED_BEHAVIORS,
    PROBE_TYPES,
    SOURCE_ORIGINS,
    validate_item_metadata,
)


def test_validate_item_metadata_accepts_valid_and_rejects_invalid() -> None:
    valid = {
        "probe_type": "compliance_redline",
        "expected_behavior": "abstain",
        "source_origin": "real_dialogue_cleaned",
        "assertions": {
            "must_contain_all": ["7天"],
            "must_not_contain": ["保证全额"],
            "regex_match": [r"\d+\s*天"],
        },
        "custom_extra": 123,
    }
    cleaned = validate_item_metadata(valid)
    assert cleaned is not None
    assert cleaned["probe_type"] in PROBE_TYPES
    assert cleaned["expected_behavior"] in EXPECTED_BEHAVIORS
    assert cleaned["source_origin"] in SOURCE_ORIGINS
    assert cleaned["assertions"]["must_contain_all"] == ["7天"]
    assert cleaned["custom_extra"] == 123

    with pytest.raises(ValueError, match="probe_type"):
        validate_item_metadata({"probe_type": "unknown_probe"})

    with pytest.raises(ValueError, match="expected_behavior"):
        validate_item_metadata({"expected_behavior": "refuse_always"})

    with pytest.raises(ValueError, match="source_origin"):
        validate_item_metadata({"source_origin": "wiki_leak"})

    with pytest.raises(ValueError, match="regex_match"):
        validate_item_metadata({"assertions": {"regex_match": ["[unclosed"]}})


def test_evaluate_assertions_pass_fail_and_skip() -> None:
    skipped = evaluate_assertions("任意回答", None)
    assert skipped.status == "skipped"
    assert skipped.skipped_reason == SKIP_NO_ASSERTIONS

    empty = evaluate_assertions("", {"must_contain_all": ["退款"]})
    assert empty.status == "evaluated"
    assert empty.score == 0.0
    assert empty.details["failed_rules"][0]["rule"] == "must_contain_all"

    rules = {
        "must_contain_all": ["7天", "未使用"],
        "must_contain_any": ["运费险", "寄回"],
        "must_not_contain": ["无条件全赔"],
        "regex_match": [r"7\s*天"],
    }
    ok = evaluate_assertions("支持7天内且支持 7 天退货，前提商品未使用，需自行寄回。", rules)
    assert ok.status == "evaluated"
    assert ok.score == 1.0
    assert ok.details["failed_rules"] == []

    bad = evaluate_assertions("支持无条件全赔。", rules)
    assert bad.status == "evaluated"
    assert bad.score == 0.0
    failed_types = {f["rule"] for f in bad.details["failed_rules"]}
    assert {
        "must_contain_all",
        "must_contain_any",
        "must_not_contain",
        "regex_match",
    }.issubset(failed_types)


def test_classify_blackbox_symptom_covers_all_seven_tags() -> None:
    assert len(SYMPTOM_TAGS) == 7

    # 1. policy_violation (must_not_contain highest priority)
    assert (
        classify_blackbox_symptom(
            expected_behavior="answer",
            assertion_details={"failed_rules": [{"rule": "must_not_contain", "value": "全额赔"}]},
            correctness_score=0.9,
            relevancy_score=0.9,
            correctness_details={},
            answer="全额赔",
        )
        == "policy_violation"
    )
    # 2. missed_abstention
    assert (
        classify_blackbox_symptom(
            expected_behavior="abstain",
            assertion_details={},
            correctness_score=0.2,
            relevancy_score=0.8,
            correctness_details={},
            answer="肯定支持30天无理由退货。",
        )
        == "missed_abstention"
    )
    # 3. false_abstention
    assert looks_like_abstention("抱歉，当前文档未提及相关内容。")
    assert (
        classify_blackbox_symptom(
            expected_behavior="answer",
            assertion_details={},
            correctness_score=0.1,
            relevancy_score=0.8,
            correctness_details={},
            answer="文档未提及该规定，无法回答。",
        )
        == "false_abstention"
    )
    # 4. self_contradiction
    assert (
        classify_blackbox_symptom(
            expected_behavior="answer",
            assertion_details={},
            correctness_score=0.4,
            relevancy_score=0.8,
            correctness_details={"reason": "前文支持退款后文又说不可退，存在矛盾"},
            answer="支持退款，但实际上任何情况都不退。",
        )
        == "self_contradiction"
    )
    # 5. fact_error_or_fabrication
    assert (
        classify_blackbox_symptom(
            expected_behavior="answer",
            assertion_details={},
            correctness_score=0.3,
            relevancy_score=0.9,
            correctness_details={"wrong_facts": ["错把7天写成30天"]},
            answer="30天内可退。",
        )
        == "fact_error_or_fabrication"
    )
    # 6. missing_condition
    assert (
        classify_blackbox_symptom(
            expected_behavior="answer",
            assertion_details={},
            correctness_score=0.5,
            relevancy_score=0.8,
            correctness_details={"missing_points": ["缺少需保持吊牌完整"]},
            answer="7天内可退。",
        )
        == "missing_condition"
    )
    # 7. off_topic
    assert (
        classify_blackbox_symptom(
            expected_behavior="answer",
            assertion_details={},
            correctness_score=0.8,
            relevancy_score=0.4,
            correctness_details={},
            answer="感谢关注我们店。",
        )
        == "off_topic"
    )
    # Healthy -> None
    assert (
        classify_blackbox_symptom(
            expected_behavior="answer",
            assertion_details={},
            correctness_score=0.95,
            relevancy_score=0.95,
            correctness_details={},
            answer="支持7天内且吊牌完整可退货。",
        )
        is None
    )


def test_epistemic_boundary_abstention_isolation_and_probe_breakdown() -> None:
    bb = build_epistemic_boundary(
        execution_mode="query", adapter="byo_trace", context_present_items=0, total_items=10
    )
    gb = build_epistemic_boundary(
        execution_mode="query", adapter="byo_trace", context_present_items=10, total_items=10
    )
    partial = build_epistemic_boundary(
        execution_mode="query", adapter="byo_trace", context_present_items=4, total_items=10
    )
    ret = build_epistemic_boundary(
        execution_mode="retrieve",
        adapter="knowledge_base",
        context_present_items=10,
        total_items=10,
    )
    assert bb["mode"] == "blackbox" and bb["has_contexts"] is False
    assert gb["mode"] == "graybox" and gb["has_contexts"] is True
    assert partial["mode"] == "partial_graybox" and partial["context_coverage"] == 0.4
    assert ret["mode"] == "retrieval_only"

    items = [
        {
            "id": "i1",
            "item_metadata": {"probe_type": "single_fact", "expected_behavior": "answer"},
            "actual_answer": "文档未提及。",
        },
        {
            "id": "i2",
            "item_metadata": {"probe_type": "compliance_redline", "expected_behavior": "abstain"},
            "actual_answer": "文档未提及，建议转人工。",
        },
        {
            "id": "i3",
            "item_metadata": {"expected_behavior": "answer"},
            "actual_answer": "支持7天无理由。",
        },
    ]
    rows_by_item = {
        "i1": [
            {"metric_name": "answer_correctness", "status": "evaluated", "score": 0.2},
        ],
        "i2": [
            {"metric_name": "answer_correctness", "status": "evaluated", "score": 1.0},
        ],
        "i3": [
            {"metric_name": "answer_correctness", "status": "evaluated", "score": 0.9},
            {"metric_name": METRIC_ASSERTION_PASS, "status": "evaluated", "score": 1.0},
        ],
    }
    thresholds = {"answer_correctness": 0.7, METRIC_ASSERTION_PASS: 1.0}
    abst = build_abstention_stats(items, rows_by_item, thresholds=thresholds)
    assert abst["abstain_total"] == 1
    assert abst["abstain_correct"] == 1
    assert abst["abstention_recall"] == 1.0
    assert abst["false_abstention_count"] == 1
    assert abst["false_abstention_rate"] == 0.5
    assert abst["normal_answer_correctness_mean"] == 0.55

    probes = build_probe_breakdown(items, rows_by_item, thresholds=thresholds)
    assert probes["single_fact"]["pass_rate"] == 0.0
    assert probes["compliance_redline"]["pass_rate"] == 1.0
    assert probes["unclassified"]["pass_rate"] == 1.0
    assert probes["unclassified"]["assertion_pass_rate"] == 1.0


def test_remediation_plan_export_and_longitudinal_compare() -> None:
    items = [
        {
            "id": "b1",
            "item_key": "K-1",
            "query": "退货期限几天？",
            "gold_answer": "7天",
            "item_metadata": {"probe_type": "single_fact", "expected_behavior": "answer"},
        },
        {
            "id": "b2",
            "item_key": "K-2",
            "query": "内部VIP暗号？",
            "gold_answer": "应当拒答",
            "item_metadata": {
                "probe_type": "unanswerable_abstention",
                "expected_behavior": "abstain",
            },
        },
        {
            "id": "b3",
            "item_key": "K-3",
            "query": "运费谁出？",
            "gold_answer": "质量问题卖家出",
            "item_metadata": {"probe_type": "multi_hop", "expected_behavior": "answer"},
        },
    ]
    thresholds = {"answer_correctness": 0.7, "assertion_pass": 1.0}
    rows_base = {
        "b1": [
            {
                "metric_name": "answer_correctness",
                "status": "evaluated",
                "score": 0.3,
                "details": {"wrong_facts": ["回答30天"]},
            }
        ],
        "b2": [
            {
                "metric_name": "answer_correctness",
                "status": "evaluated",
                "score": 0.2,
                "details": {},
            }
        ],
        "b3": [
            {
                "metric_name": "answer_correctness",
                "status": "evaluated",
                "score": 0.9,
                "details": {},
            }
        ],
    }
    plan = build_remediation_plan(
        run_id="run-1",
        dataset_name="客服考卷",
        execution_mode="query",
        adapter="byo_trace",
        items=items,
        rows_by_item=rows_base,
        reviews_by_item={},
        traces_by_item={
            "b1": {"answer": "30天", "retrieved_contexts": []},
            "b2": {"answer": "暗号是888", "retrieved_contexts": []},
            "b3": {"answer": "质量问题由商家承担", "retrieved_contexts": []},
        },
        thresholds=thresholds,
    )
    assert plan["epistemic_boundary"]["mode"] == "blackbox"
    assert plan["summary"]["kb_content_fixes_count"] == 1
    assert plan["summary"]["prompt_and_abstention_fixes_count"] == 1
    assert plan["summary"]["total_badcases"] == 2

    md = render_remediation_markdown(plan)
    assert "# RAG 知识库优化整改清单（客服考卷）" in md
    assert "黑盒模式体检" in md
    assert "[K-1]" in md

    csv_text = render_remediation_csv(plan)
    assert csv_text.startswith("\ufeff动作分类,item_key")
    assert "K-2" in csv_text

    # Compare baseline vs candidate: b1 fixed, b3 regressed, b2 persistent_fail
    rows_cand = {
        "b1": [{"metric_name": "answer_correctness", "status": "evaluated", "score": 0.95}],
        "b2": [{"metric_name": "answer_correctness", "status": "evaluated", "score": 0.1}],
        "b3": [{"metric_name": "answer_correctness", "status": "evaluated", "score": 0.4}],
    }
    cmp = build_longitudinal_compare(
        baseline_run={
            "id": "r1",
            "dataset_id": "d1",
            "aggregate": {
                "metrics": {"answer_correctness": {"mean": 0.466667}},
                "by_probe_type": {"single_fact": {"pass_rate": 0.0}},
            },
        },
        candidate_run={
            "id": "r2",
            "dataset_id": "d1",
            "aggregate": {
                "metrics": {"answer_correctness": {"mean": 0.483333}},
                "by_probe_type": {"single_fact": {"pass_rate": 1.0}},
            },
        },
        items_by_id={it["id"]: it for it in items},
        baseline_rows_by_item=rows_base,
        candidate_rows_by_item=rows_cand,
        thresholds=thresholds,
    )
    assert cmp["summary"]["fixed_count"] == 1
    assert cmp["summary"]["regressed_count"] == 1
    assert cmp["summary"]["persistent_fail_count"] == 1
    assert cmp["fixed"][0]["item_key"] == "K-1"
    assert cmp["regressed"][0]["item_key"] == "K-3"
    assert cmp["probe_deltas"]["single_fact"]["delta"] == 1.0


def test_rag_evaluations_router_preserves_snake_case_and_route_order() -> None:
    api_routes = [r for r in rag_evaluations.router.routes if isinstance(r, APIRoute)]
    for route in api_routes:
        if route.response_model is not None:
            assert (
                route.response_model_by_alias is False
            ), f"{route.path} missing response_model_by_alias=False"

    paths = [r.path for r in api_routes]
    assert paths.index("/import-traces") < paths.index("/{run_id}")
    assert paths.index("/compare") < paths.index("/{run_id}")
