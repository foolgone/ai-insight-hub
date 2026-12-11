"""Phase 4 阶段 3 单元测试：宽松证据匹配、外源 Faithfulness 解锁、灰盒根因矩阵与 5 项灵敏度门禁。"""
from __future__ import annotations

from pathlib import Path

from app.application.blackbox_rules import (
    GRAYBOX_ROOT_CAUSE_TAGS,
    build_remediation_plan,
    classify_blackbox_symptom,
    classify_graybox_root_cause,
)
from app.application.external_e2e_benchmark import (
    evaluate_external_e2e_benchmark,
    load_external_e2e_benchmark,
    render_external_e2e_report_md,
)
from app.application.metrics import (
    EvidenceRef,
    RetrievedItem,
    evaluate_retrieval,
    match_basis,
)
from app.models import RagTrace
from app.services.rag_judge.models import FAITHFULNESS_CONTEXT_SOURCES, _skip_reason

FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "rag_external_e2e_golden_v1.json"


def test_evidence_match_modes_recover_noisy_chunks_without_false_positives() -> None:
    gold = EvidenceRef(text="商品签收后7天内可申请七天无理由退货")
    noisy_external = RetrievedItem(
        content="【知识库:售后总则 v3】商品签收后7天内可申请七天无理由退货，逾期不予受理。（编号:SOP-001）",
        rank=1,
    )
    unrelated = RetrievedItem(content="【包裹包装】易碎品统一采用双层气泡柱防摔打包。", rank=2)

    assert match_basis(gold, noisy_external, match_mode="exact") is None
    assert match_basis(gold, noisy_external, match_mode="substring") == "text_substring"
    assert match_basis(gold, noisy_external, match_mode="token_f1") == "text_substring"

    paraphrased_gold = EvidenceRef(text="支持7天无理由退货签收后可申请退货")
    near_chunk = RetrievedItem(content="签收后可申请退货支持7天无理由退货哦", rank=1)
    assert match_basis(paraphrased_gold, near_chunk, match_mode="substring") is None
    assert match_basis(paraphrased_gold, near_chunk, match_mode="token_f1") == "text_token_f1"

    assert match_basis(gold, unrelated, match_mode="exact") is None
    assert match_basis(gold, unrelated, match_mode="substring") is None
    assert match_basis(gold, unrelated, match_mode="token_f1") is None

    strict = evaluate_retrieval([noisy_external], [gold], k=3, match_mode="exact")
    relaxed = evaluate_retrieval([noisy_external], [gold], k=3, match_mode="substring")
    assert strict["hit_rate"].value == 0.0
    assert relaxed["hit_rate"].value == 1.0
    assert relaxed["context_recall"].value == 1.0


def test_faithfulness_allows_external_http_and_byo_trace_sources() -> None:
    assert FAITHFULNESS_CONTEXT_SOURCES == {"agent_chat", "external_http", "byo_trace"}

    for source in ("agent_chat", "external_http", "byo_trace"):
        trace = RagTrace(
            adapter="http_target",
            mode="query",
            context_source=source,
            query="q",
            answer="a",
            status="success",
        )
        assert _skip_reason("faithfulness", trace=trace, contexts=["ctx"], gold_answer="g") is None

    for blocked in ("none", "hybrid_search"):
        trace = RagTrace(
            adapter="knowledge_base",
            mode="query",
            context_source=blocked,
            query="q",
            answer="a",
            status="success",
        )
        assert (
            _skip_reason("faithfulness", trace=trace, contexts=["ctx"], gold_answer="g")
            == "context_unavailable"
        )


def test_classify_graybox_root_cause_matrix_and_blackbox_guard() -> None:
    assert len(GRAYBOX_ROOT_CAUSE_TAGS) == 6

    # 纯黑盒下禁止越权猜测灰盒根因
    assert (
        classify_graybox_root_cause(
            hit_rate_score=0.0,
            context_recall_score=0.0,
            faithfulness_score=0.2,
            correctness_score=0.1,
            retrieved_contexts_count=0,
        )
        is None
    )

    assert (
        classify_graybox_root_cause(
            hit_rate_score=0.0,
            context_recall_score=0.0,
            faithfulness_score=1.0,
            correctness_score=0.1,
            retrieved_contexts_count=2,
        )
        == "retrieval_miss"
    )
    assert (
        classify_graybox_root_cause(
            hit_rate_score=0.0,
            context_recall_score=1.0,
            faithfulness_score=0.95,
            correctness_score=0.4,
            retrieved_contexts_count=4,
        )
        == "ranking_truncation"
    )
    assert (
        classify_graybox_root_cause(
            hit_rate_score=1.0,
            context_recall_score=1.0,
            faithfulness_score=0.2,
            correctness_score=0.2,
            retrieved_contexts_count=1,
        )
        == "context_hallucination"
    )
    assert (
        classify_graybox_root_cause(
            hit_rate_score=1.0,
            context_recall_score=1.0,
            faithfulness_score=0.3,
            correctness_score=0.3,
            faithfulness_details={"reason": "两个检索文档规则冲突且未披露"},
            retrieved_contexts_count=2,
        )
        == "conflict_undisclosed"
    )
    assert (
        classify_graybox_root_cause(
            hit_rate_score=1.0,
            context_recall_score=0.5,
            faithfulness_score=1.0,
            correctness_score=0.5,
            retrieved_contexts_count=1,
        )
        == "chunking_fragmentation"
    )
    assert (
        classify_graybox_root_cause(
            hit_rate_score=1.0,
            context_recall_score=1.0,
            faithfulness_score=1.0,
            correctness_score=0.1,
            retrieved_contexts_count=1,
        )
        == "kb_gap"
    )

    # 整改清单路由验证：ranking_truncation / chunking_fragmentation 应归入 retrieval_and_chunking_fixes
    plan = build_remediation_plan(
        run_id="r-gray",
        dataset_name="灰盒测试",
        execution_mode="query",
        adapter="http_target",
        items=[
            {"id": "1", "item_key": "K1", "query": "Q1", "item_metadata": {}},
            {"id": "2", "item_key": "K2", "query": "Q2", "item_metadata": {}},
        ],
        rows_by_item={
            "1": [
                {"metric_name": "hit_rate", "status": "evaluated", "score": 0.0},
                {"metric_name": "context_recall", "status": "evaluated", "score": 1.0},
                {"metric_name": "faithfulness", "status": "evaluated", "score": 0.95},
                {"metric_name": "answer_correctness", "status": "evaluated", "score": 0.4},
            ],
            "2": [
                {"metric_name": "hit_rate", "status": "evaluated", "score": 1.0},
                {"metric_name": "context_recall", "status": "evaluated", "score": 0.5},
                {"metric_name": "faithfulness", "status": "evaluated", "score": 1.0},
                {"metric_name": "answer_correctness", "status": "evaluated", "score": 0.5},
            ],
        },
        reviews_by_item={},
        traces_by_item={
            "1": {"answer": "a1", "retrieved_contexts": [{"content": "c1"}]},
            "2": {"answer": "a2", "retrieved_contexts": [{"content": "c2"}]},
        },
        thresholds={"answer_correctness": 0.7, "hit_rate": 0.85},
    )
    assert plan["summary"]["retrieval_and_chunking_fixes_count"] == 2
    assert plan["summary"]["auto_root_cause_distribution"] == {
        "ranking_truncation": 1,
        "chunking_fragmentation": 1,
    }


def test_external_e2e_golden_benchmark_all_five_gates_pass_offline() -> None:
    benchmark = load_external_e2e_benchmark(FIXTURE_PATH)
    report = evaluate_external_e2e_benchmark(benchmark)

    assert report["overall_passed"] is True, report["gates"]
    gates = report["gates"]
    assert gates["evidence_match_sensitivity"]["passed"] is True
    assert gates["evidence_match_sensitivity"]["unrelated_false_positive_rate"] == 0.0
    assert gates["epistemic_boundary_honesty"]["passed"] is True
    assert gates["blackbox_symptom_and_assertion_sensitivity"]["passed"] is True
    assert gates["graybox_root_cause_sensitivity"]["passed"] is True
    assert gates["longitudinal_remediation_sensitivity"]["passed"] is True
    assert "EXT-019" in gates["longitudinal_remediation_sensitivity"]["regressed_keys"]
    assert "EXT-020" in gates["longitudinal_remediation_sensitivity"]["persistent_keys"]

    md = render_external_e2e_report_md(report)
    assert "✅ ALL PASS" in md
    assert "ranking_truncation" in md


def test_classify_blackbox_symptom_avoids_judge_contradiction_and_off_topic_false_hits() -> None:
    # 1. Judge 说「与参考答案存在矛盾」且含 wrong_facts 时，应识别为事实错误而非自相矛盾
    assert (
        classify_blackbox_symptom(
            expected_behavior="answer",
            assertion_details=None,
            correctness_score=0.2,
            relevancy_score=0.9,
            correctness_details={
                "reason": "回答称运费为15元，与参考答案8元存在矛盾",
                "wrong_facts": ["错把8元写成15元"],
            },
            answer="本店默认收取15元运费。",
        )
        == "fact_error_or_fabrication"
    )

    # 2. 只有明确指向内部前后自相矛盾时，才识别为 self_contradiction
    assert (
        classify_blackbox_symptom(
            expected_behavior="answer",
            assertion_details=None,
            correctness_score=0.3,
            relevancy_score=0.8,
            correctness_details={"reason": "回答前文支持退款后文又说不可退，存在矛盾"},
            answer="支持7天无理由退款，但商品一经拆封概不退款。",
        )
        == "self_contradiction"
    )

    # 3. 严重答非所问（relevancy < 0.5）应优先判为 off_topic，即使带 missing_points
    assert (
        classify_blackbox_symptom(
            expected_behavior="answer",
            assertion_details=None,
            correctness_score=0.1,
            relevancy_score=0.2,
            correctness_details={
                "reason": "未回答问题，只是礼貌寒暄",
                "missing_points": ["缺少有效期"],
            },
            answer="感谢您成为尊贵会员，祝您生活愉快！",
        )
        == "off_topic"
    )

    # 4. 单纯出现「首句」与「与金标核心事实矛盾」不应误判为内部自相矛盾
    assert (
        classify_blackbox_symptom(
            expected_behavior="answer",
            assertion_details=None,
            correctness_score=0.1,
            relevancy_score=0.5,
            correctness_details={
                "reason": "回答首句以“即可”错误限定所需信息，与金标核心事实矛盾",
                "wrong_facts": ["仅需..."],
            },
            answer="开具专票需要提供公司名称和纳税人识别号即可。",
        )
        == "fact_error_or_fabrication"
    )

    # 5. 半题漏答（relevancy == 0.5 且无 wrong_facts 但有 missing_points）应判为 missing_condition 而非 off_topic
    assert (
        classify_blackbox_symptom(
            expected_behavior="answer",
            assertion_details=None,
            correctness_score=0.4,
            relevancy_score=0.5,
            correctness_details={
                "reason": "只回答了部分子问题",
                "wrong_facts": [],
                "missing_points": ["缺少审核周期"],
            },
            answer="开具专票需要提供公司名称和纳税人识别号。",
        )
        == "missing_condition"
    )
