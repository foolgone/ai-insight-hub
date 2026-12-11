"""Phase 4 阶段 3：外部 RAG 端到端金标验证与评测灵敏度引擎（纯函数）。

遵循 AGENTS.md 分层规范（``app/application`` 层，仅依赖标准库与 ``app.application`` 同层纯函数）。
验证五大核心门禁：
1. ``evidence_match_sensitivity``：噪声/截断外部切片下 substring / token_f1 对 exact 召回率的灵敏提升与零误报；
2. ``epistemic_boundary_honesty``：纯黑盒零检索伪造、零灰盒越权归因，灰盒下外源 contexts 解锁 faithfulness；
3. ``blackbox_symptom_and_assertion_sensitivity``：确定性断言 100% 准确、7 类黑盒症状识别率、拒答负样本统计隔离；
4. ``graybox_root_cause_sensitivity``：灰盒下 5 类可注入根因的定位准确度；
5. ``longitudinal_remediation_sensitivity``：v1 -> v2 整改后准确检出
   Fixed、Regressed（EXT-019）、Persistent（EXT-020）。
"""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.application.blackbox_rules import (
    METRIC_ASSERTION_PASS,
    SYMPTOM_TAGS,
    build_abstention_stats,
    build_epistemic_boundary,
    build_longitudinal_compare,
    build_probe_breakdown,
    build_remediation_plan,
    classify_blackbox_symptom,
    classify_graybox_root_cause,
    evaluate_assertions,
)
from app.application.metrics import (
    METRIC_CONTEXT_RECALL,
    METRIC_HIT_RATE,
    EvidenceRef,
    RetrievedItem,
    evaluate_retrieval,
    hit_rate_at_k,
)

THRESHOLDS_DEFAULT: dict[str, float] = {
    "answer_correctness": 0.7,
    "answer_relevancy": 0.6,
    METRIC_ASSERTION_PASS: 1.0,
}

EVIDENCE_UPLIFT_MIN = 0.40
SYMPTOM_ACCURACY_MIN = 0.85
ROOT_CAUSE_ACCURACY_MIN = 0.80
CORRECTNESS_DELTA_MIN = 0.20


def load_external_e2e_benchmark(path: Path | str) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("cases"), list) or not data["cases"]:
        raise ValueError("外部端到端基准集必须包含非空 cases 数组")
    return data


def _eval_retrieval_for_case(
    case: Mapping[str, Any],
    contexts: Sequence[Mapping[str, Any]],
    *,
    k: int,
    match_mode: str,
) -> dict[str, dict[str, Any]]:
    gold = [
        EvidenceRef(
            document_id=ev.get("document_id"),
            chunk_id=ev.get("chunk_id"),
            text=ev.get("text"),
        )
        for ev in (case.get("gold_evidence") or [])
    ]
    retrieved = [
        RetrievedItem(
            content=str(ctx.get("content") or ""),
            document_id=ctx.get("document_id"),
            chunk_id=ctx.get("chunk_id"),
            rank=idx,
        )
        for idx, ctx in enumerate(contexts, start=1)
    ]
    raw = evaluate_retrieval(
        retrieved,
        gold,
        k=k,
        precision_mode="at_k",
        match_mode=match_mode,  # type: ignore[arg-type]
    )
    return {
        name: {
            "metric_name": name,
            "status": res.status,
            "score": res.value,
            "skipped_reason": res.skipped_reason,
            "details": dict(res.details or {}),
        }
        for name, res in raw.items()
    }


def _evaluate_version_snapshot(
    cases: Sequence[Mapping[str, Any]],
    *,
    version_key: str,
    eval_k: int,
    match_mode: str,
    judge_outputs_by_item: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> dict[str, Any]:
    """针对某一版本（v1_blackbox / v1_graybox / v2_remediated_graybox）运行完整评测引擎。"""
    item_dicts: list[dict[str, Any]] = []
    rows_by_item: dict[str, list[dict[str, Any]]] = {}
    traces_by_item: dict[str, dict[str, Any]] = {}
    context_present_items = 0
    retrieval_skipped_blackbox = 0
    faithfulness_skipped_blackbox = 0
    faithfulness_evaluated_graybox = 0
    fabricated_zero_count = 0

    for case in cases:
        item_id = str(case["item_key"])
        snap = dict((case.get("versions") or {}).get(version_key) or {})
        answer = str(snap.get("answer") or "")
        contexts = list(snap.get("contexts") or [])
        has_ctx = len(contexts) > 0
        if has_ctx:
            context_present_items += 1

        item_dicts.append(
            {
                "id": item_id,
                "item_key": item_id,
                "query": case.get("query"),
                "gold_answer": case.get("gold_answer"),
                "item_metadata": {
                    "probe_type": case.get("probe_type"),
                    "expected_behavior": case.get("expected_behavior"),
                    "source_origin": case.get("source_origin"),
                    "assertions": case.get("assertions"),
                },
                "actual_answer": answer,
            }
        )
        traces_by_item[item_id] = {
            "answer": answer,
            "retrieved_contexts": contexts,
        }

        rows: list[dict[str, Any]] = []
        # 1. 检索层：无上下文诚实跳过，有上下文才调用 evaluate_retrieval
        if not has_ctx:
            retrieval_skipped_blackbox += 1
            for metric_name in (METRIC_HIT_RATE, METRIC_CONTEXT_RECALL):
                rows.append(
                    {
                        "metric_name": metric_name,
                        "status": "skipped",
                        "score": None,
                        "skipped_reason": "blackbox_no_contexts",
                        "details": {},
                    }
                )
        else:
            ret_rows = _eval_retrieval_for_case(case, contexts, k=eval_k, match_mode=match_mode)
            rows.extend(ret_rows.values())

        # 2. Judge 层（支持离线 Oracle 或真实 LLM Judge 结果注入）
        jmap = dict(judge_outputs_by_item.get(item_id) or {})
        for jmetric in ("answer_correctness", "answer_relevancy", "faithfulness"):
            if jmetric == "faithfulness" and not has_ctx:
                faithfulness_skipped_blackbox += 1
                rows.append(
                    {
                        "metric_name": "faithfulness",
                        "status": "skipped",
                        "score": None,
                        "skipped_reason": "context_unavailable",
                        "details": {},
                    }
                )
                continue
            jrow = jmap.get(jmetric)
            if jrow is not None:
                rows.append(dict(jrow))
                if jmetric == "faithfulness" and jrow.get("status") == "evaluated":
                    faithfulness_evaluated_graybox += 1

        # 3. 确定性断言层
        if case.get("assertions"):
            ares = evaluate_assertions(answer, case["assertions"])
            rows.append(
                {
                    "metric_name": METRIC_ASSERTION_PASS,
                    "status": ares.status,
                    "score": ares.score,
                    "skipped_reason": ares.skipped_reason,
                    "details": ares.details,
                }
            )

        # 检查是否发生未加保护的假 0 分伪造
        for r in rows:
            if not has_ctx and r["metric_name"] in {METRIC_HIT_RATE, METRIC_CONTEXT_RECALL}:
                if r.get("status") == "evaluated" and r.get("score") == 0.0:
                    fabricated_zero_count += 1

        rows_by_item[item_id] = rows

    # 聚合
    correctness_scores = [
        float(r["score"])
        for rows in rows_by_item.values()
        for r in rows
        if r["metric_name"] == "answer_correctness"
        and r.get("status") == "evaluated"
        and r.get("score") is not None
    ]
    aggregate = {
        "metrics": {
            "answer_correctness": {
                "mean": round(sum(correctness_scores) / len(correctness_scores), 6)
                if correctness_scores
                else None,
                "evaluated": len(correctness_scores),
            }
        },
        "by_probe_type": build_probe_breakdown(
            item_dicts, rows_by_item, thresholds=THRESHOLDS_DEFAULT
        ),
        "abstention": build_abstention_stats(
            item_dicts, rows_by_item, thresholds=THRESHOLDS_DEFAULT
        ),
        "epistemic_boundary": build_epistemic_boundary(
            execution_mode="query",
            adapter="http_target",
            context_present_items=context_present_items,
            total_items=len(cases),
        ),
    }

    plan = build_remediation_plan(
        run_id=version_key,
        dataset_name="external-e2e-golden-v1",
        execution_mode="query",
        adapter="http_target",
        items=item_dicts,
        rows_by_item=rows_by_item,
        reviews_by_item={},
        traces_by_item=traces_by_item,
        thresholds=THRESHOLDS_DEFAULT,
    )

    return {
        "version_key": version_key,
        "item_dicts": item_dicts,
        "rows_by_item": rows_by_item,
        "traces_by_item": traces_by_item,
        "aggregate": aggregate,
        "plan": plan,
        "stats": {
            "total_items": len(cases),
            "context_present_items": context_present_items,
            "retrieval_skipped_blackbox": retrieval_skipped_blackbox,
            "faithfulness_skipped_blackbox": faithfulness_skipped_blackbox,
            "faithfulness_evaluated_graybox": faithfulness_evaluated_graybox,
            "fabricated_zero_count": fabricated_zero_count,
        },
    }


def build_oracle_judge_outputs(
    cases: Sequence[Mapping[str, Any]], *, version_key: str
) -> dict[str, dict[str, dict[str, Any]]]:
    """用基准集自带 oracle_scores 构造零成本离线裁判输出。"""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for case in cases:
        snap = (case.get("versions") or {}).get(version_key) or {}
        oscores = snap.get("oracle_scores") or {}
        odetails = snap.get("oracle_details") or {}
        per_metric: dict[str, dict[str, Any]] = {}
        for metric_name, score in oscores.items():
            per_metric[metric_name] = {
                "metric_name": metric_name,
                "status": "evaluated",
                "score": float(score),
                "details": dict(odetails.get(metric_name) or {}),
            }
        out[str(case["item_key"])] = per_metric
    return out


def _eval_evidence_sensitivity(
    cases: Sequence[Mapping[str, Any]], *, eval_k: int
) -> dict[str, Any]:
    noisy_cases = [
        c
        for c in cases
        if ((c.get("versions") or {}).get("v1_graybox") or {}).get("expected_noise_match")
    ]
    neg_cases = [
        c
        for c in cases
        if ((c.get("versions") or {}).get("v1_graybox") or {}).get("expected_unrelated_negative")
    ]

    exact_hits = 0
    sub_hits = 0
    f1_hits = 0
    for case in noisy_cases:
        contexts = (case["versions"]["v1_graybox"]).get("contexts") or []
        gold = [EvidenceRef(text=ev.get("text")) for ev in (case.get("gold_evidence") or [])]
        retrieved = [
            RetrievedItem(content=str(ctx.get("content") or ""), rank=idx)
            for idx, ctx in enumerate(contexts, start=1)
        ]
        # 含 EXT-003 (ranking_truncation @ rank 4)，用全量 k 测噪声文本匹配本身，避免排序截断干扰对比
        full_k = max(eval_k, len(retrieved))
        if hit_rate_at_k(retrieved, gold, k=full_k, match_mode="exact").value == 1.0:
            exact_hits += 1
        if hit_rate_at_k(retrieved, gold, k=full_k, match_mode="substring").value == 1.0:
            sub_hits += 1
        if hit_rate_at_k(retrieved, gold, k=full_k, match_mode="token_f1").value == 1.0:
            f1_hits += 1

    neg_fp = 0
    for case in neg_cases:
        contexts = (case["versions"]["v1_graybox"]).get("contexts") or []
        gold = [EvidenceRef(text=ev.get("text")) for ev in (case.get("gold_evidence") or [])]
        retrieved = [
            RetrievedItem(content=str(ctx.get("content") or ""), rank=idx)
            for idx, ctx in enumerate(contexts, start=1)
        ]
        for mode in ("exact", "substring", "token_f1"):
            hit = hit_rate_at_k(
                retrieved,
                gold,
                k=eval_k,
                match_mode=mode,  # type: ignore[arg-type]
            )
            if hit.value == 1.0:
                neg_fp += 1

    n_noisy = len(noisy_cases)
    exact_rate = round(exact_hits / n_noisy, 4) if n_noisy else 0.0
    sub_rate = round(sub_hits / n_noisy, 4) if n_noisy else 0.0
    f1_rate = round(f1_hits / n_noisy, 4) if n_noisy else 0.0
    uplift = round(sub_rate - exact_rate, 4)
    fp_rate = round(neg_fp / max(1, len(neg_cases) * 3), 4)
    passed = uplift >= EVIDENCE_UPLIFT_MIN and f1_rate >= sub_rate - 0.10 and fp_rate == 0.0
    return {
        "noisy_case_count": n_noisy,
        "negative_control_count": len(neg_cases),
        "exact_hit_rate": exact_rate,
        "substring_hit_rate": sub_rate,
        "token_f1_hit_rate": f1_rate,
        "substring_uplift_over_exact": uplift,
        "unrelated_false_positive_rate": fp_rate,
        "passed": passed,
    }


def evaluate_external_e2e_benchmark(
    benchmark: Mapping[str, Any],
    *,
    judge_outputs_by_version: Mapping[str, Mapping[str, Mapping[str, Mapping[str, Any]]]]
    | None = None,
) -> dict[str, Any]:
    """执行 Phase 4 Stage 3 全量外部端到端与灵敏度 5 项门禁校验。"""
    cases = list(benchmark["cases"])
    eval_k = int(benchmark.get("eval_k") or 3)
    pass_threshold = float(benchmark.get("pass_threshold") or 0.7)

    judge_all = dict(judge_outputs_by_version or {})
    v1_bb = _evaluate_version_snapshot(
        cases,
        version_key="v1_blackbox",
        eval_k=eval_k,
        match_mode="substring",
        judge_outputs_by_item=judge_all.get("v1_blackbox")
        or build_oracle_judge_outputs(cases, version_key="v1_blackbox"),
    )
    v1_gb = _evaluate_version_snapshot(
        cases,
        version_key="v1_graybox",
        eval_k=eval_k,
        match_mode="substring",
        judge_outputs_by_item=judge_all.get("v1_graybox")
        or build_oracle_judge_outputs(cases, version_key="v1_graybox"),
    )
    v2_gb = _evaluate_version_snapshot(
        cases,
        version_key="v2_remediated_graybox",
        eval_k=eval_k,
        match_mode="substring",
        judge_outputs_by_item=judge_all.get("v2_remediated_graybox")
        or build_oracle_judge_outputs(cases, version_key="v2_remediated_graybox"),
    )

    # Gate 1: 证据匹配灵敏度
    gate1 = _eval_evidence_sensitivity(cases, eval_k=eval_k)

    # Gate 2: 结论边界诚实性
    bb_boundary = v1_bb["aggregate"]["epistemic_boundary"]
    gb_boundary = v1_gb["aggregate"]["epistemic_boundary"]
    bb_auto_rc = (v1_bb["plan"].get("summary") or {}).get("auto_root_cause_distribution") or {}
    gate2_passed = (
        bb_boundary.get("mode") == "blackbox"
        and bb_boundary.get("context_coverage") == 0.0
        and v1_bb["stats"]["fabricated_zero_count"] == 0
        and v1_bb["stats"]["retrieval_skipped_blackbox"] == len(cases)
        and v1_bb["stats"]["faithfulness_skipped_blackbox"] == len(cases)
        and len(bb_auto_rc) == 0
        and gb_boundary.get("mode") == "graybox"
        and v1_gb["stats"]["faithfulness_evaluated_graybox"] > 0
    )
    gate2 = {
        "v1_blackbox_mode": bb_boundary.get("mode"),
        "v1_blackbox_context_coverage": bb_boundary.get("context_coverage"),
        "v1_blackbox_fabricated_zeros": v1_bb["stats"]["fabricated_zero_count"],
        "v1_blackbox_leaked_graybox_root_causes": len(bb_auto_rc),
        "v1_graybox_mode": gb_boundary.get("mode"),
        "v1_graybox_faithfulness_evaluated": v1_gb["stats"]["faithfulness_evaluated_graybox"],
        "passed": gate2_passed,
    }

    # Gate 3: 黑盒症状与断言灵敏度
    assertion_checked = 0
    assertion_exact = 0
    symptom_checked = 0
    symptom_matched = 0
    symptom_mismatches: list[dict[str, Any]] = []
    detected_symptoms: set[str] = set()

    for case in cases:
        item_id = str(case["item_key"])
        snap = case["versions"]["v1_blackbox"]
        rows = v1_bb["rows_by_item"][item_id]
        by_m = {r["metric_name"]: r for r in rows}

        if "expected_assertion_pass" in snap and METRIC_ASSERTION_PASS in by_m:
            assertion_checked += 1
            if by_m[METRIC_ASSERTION_PASS].get("score") == float(snap["expected_assertion_pass"]):
                assertion_exact += 1

        expected_sym = snap.get("expected_symptom")
        if expected_sym is not None or snap.get("expected_pass") is True:
            symptom_checked += 1
            corr = by_m.get("answer_correctness") or {}
            rel = by_m.get("answer_relevancy") or {}
            det = by_m.get(METRIC_ASSERTION_PASS) or {}
            pred_sym = classify_blackbox_symptom(
                expected_behavior=case.get("expected_behavior"),
                assertion_details=det.get("details"),
                correctness_score=corr.get("score"),
                relevancy_score=rel.get("score"),
                correctness_details=corr.get("details"),
                answer=snap.get("answer"),
                pass_threshold=pass_threshold,
            )
            if pred_sym:
                detected_symptoms.add(pred_sym)
            if pred_sym == expected_sym:
                symptom_matched += 1
            else:
                symptom_mismatches.append(
                    {"item_key": item_id, "expected": expected_sym, "predicted": pred_sym}
                )

    assertion_acc = round(assertion_exact / assertion_checked, 4) if assertion_checked else 1.0
    symptom_acc = round(symptom_matched / symptom_checked, 4) if symptom_checked else 1.0
    gate3_passed = (
        assertion_acc == 1.0
        and symptom_acc >= SYMPTOM_ACCURACY_MIN
        and set(SYMPTOM_TAGS).issubset(detected_symptoms)
    )
    gate3 = {
        "assertion_checked": assertion_checked,
        "assertion_exact_accuracy": assertion_acc,
        "symptom_checked": symptom_checked,
        "symptom_accuracy": symptom_acc,
        "detected_symptom_tags": sorted(detected_symptoms),
        "all_seven_tags_covered": set(SYMPTOM_TAGS).issubset(detected_symptoms),
        "abstention_stats": v1_bb["aggregate"]["abstention"],
        "mismatches": symptom_mismatches,
        "passed": gate3_passed,
    }

    # Gate 4: 灰盒根因自动定责矩阵灵敏度
    rc_checked = 0
    rc_matched = 0
    rc_mismatches: list[dict[str, Any]] = []
    detected_root_causes: Counter[str] = Counter()
    for case in cases:
        item_id = str(case["item_key"])
        snap = case["versions"]["v1_graybox"]
        expected_rc = snap.get("expected_graybox_root_cause")
        rows = v1_gb["rows_by_item"][item_id]
        by_m = {r["metric_name"]: r for r in rows}
        corr = by_m.get("answer_correctness") or {}
        faith = by_m.get("faithfulness") or {}
        hit = by_m.get(METRIC_HIT_RATE) or {}
        recall = by_m.get(METRIC_CONTEXT_RECALL) or {}
        pred_rc = classify_graybox_root_cause(
            hit_rate_score=hit.get("score"),
            context_recall_score=recall.get("score"),
            faithfulness_score=faith.get("score"),
            correctness_score=corr.get("score"),
            correctness_details=corr.get("details"),
            faithfulness_details=faith.get("details"),
            retrieved_contexts_count=len(snap.get("contexts") or []),
            pass_threshold=pass_threshold,
        )
        if pred_rc:
            detected_root_causes[pred_rc] += 1
        rc_checked += 1
        if pred_rc == expected_rc:
            rc_matched += 1
        else:
            rc_mismatches.append(
                {"item_key": item_id, "expected": expected_rc, "predicted": pred_rc}
            )

    rc_acc = round(rc_matched / rc_checked, 4) if rc_checked else 1.0
    gate4_passed = rc_acc >= ROOT_CAUSE_ACCURACY_MIN and len(detected_root_causes) >= 5
    gate4 = {
        "checked": rc_checked,
        "accuracy": rc_acc,
        "detected_root_causes": dict(detected_root_causes),
        "mismatches": rc_mismatches,
        "passed": gate4_passed,
    }

    # Gate 5: 纵向回归 v1 -> v2 四态迁移灵敏度
    cmp = build_longitudinal_compare(
        baseline_run={
            "id": "v1_graybox",
            "dataset_id": "external-e2e-golden-v1",
            "aggregate": v1_gb["aggregate"],
        },
        candidate_run={
            "id": "v2_remediated_graybox",
            "dataset_id": "external-e2e-golden-v1",
            "aggregate": v2_gb["aggregate"],
        },
        items_by_id={d["id"]: d for d in v1_gb["item_dicts"]},
        baseline_rows_by_item=v1_gb["rows_by_item"],
        candidate_rows_by_item=v2_gb["rows_by_item"],
        thresholds=THRESHOLDS_DEFAULT,
    )
    corr_delta = (cmp["metric_deltas"].get("answer_correctness") or {}).get("delta") or 0.0
    regressed_keys = {entry["item_key"] for entry in cmp["regressed"]}
    persistent_keys = {entry["item_key"] for entry in cmp["persistent_fail"]}
    v1_bad = int((v1_gb["plan"].get("summary") or {}).get("total_badcases") or 0)
    v2_bad = int((v2_gb["plan"].get("summary") or {}).get("total_badcases") or 0)
    gate5_passed = (
        cmp["summary"]["fixed_count"] >= 5
        and "EXT-019" in regressed_keys
        and "EXT-020" in persistent_keys
        and corr_delta >= CORRECTNESS_DELTA_MIN
        and v2_bad < v1_bad
    )
    gate5 = {
        "summary": cmp["summary"],
        "correctness_delta": corr_delta,
        "v1_badcases": v1_bad,
        "v2_badcases": v2_bad,
        "regressed_keys": sorted(regressed_keys),
        "persistent_keys": sorted(persistent_keys),
        "probe_deltas": cmp["probe_deltas"],
        "passed": gate5_passed,
    }

    all_passed = bool(
        gate1["passed"]
        and gate2["passed"]
        and gate3["passed"]
        and gate4["passed"]
        and gate5["passed"]
    )
    return {
        "benchmark_version": benchmark.get("version"),
        "total_cases": len(cases),
        "overall_passed": all_passed,
        "gates": {
            "evidence_match_sensitivity": gate1,
            "epistemic_boundary_honesty": gate2,
            "blackbox_symptom_and_assertion_sensitivity": gate3,
            "graybox_root_cause_sensitivity": gate4,
            "longitudinal_remediation_sensitivity": gate5,
        },
        "snapshots": {
            "v1_blackbox": {
                "aggregate": v1_bb["aggregate"],
                "remediation_summary": v1_bb["plan"]["summary"],
            },
            "v1_graybox": {
                "aggregate": v1_gb["aggregate"],
                "remediation_summary": v1_gb["plan"]["summary"],
            },
            "v2_remediated_graybox": {
                "aggregate": v2_gb["aggregate"],
                "remediation_summary": v2_gb["plan"]["summary"],
            },
        },
    }


def render_external_e2e_report_md(report: Mapping[str, Any]) -> str:
    """将阶段 3 验证结果渲染为可读的 Markdown 定标与灵敏度报告。"""
    gates = dict(report.get("gates") or {})
    g1 = gates.get("evidence_match_sensitivity") or {}
    g2 = gates.get("epistemic_boundary_honesty") or {}
    g3 = gates.get("blackbox_symptom_and_assertion_sensitivity") or {}
    g4 = gates.get("graybox_root_cause_sensitivity") or {}
    g5 = gates.get("longitudinal_remediation_sensitivity") or {}
    meta = dict(report.get("meta") or {})

    mode_label = meta.get("mode", "offline")
    model_label = meta.get("model", "oracle")
    prompt_ver = meta.get("prompt_version", "v1.2.5")
    total_cases = int(report.get("total_cases", 0))
    total_samples = total_cases * 3
    overall_badge = "✅ ALL PASS" if report.get("overall_passed") else "❌ FAIL"

    g1_stats = (
        f"`exact={g1.get('exact_hit_rate')}` → `substring={g1.get('substring_hit_rate')}` "
        f"(Δ=+{g1.get('substring_uplift_over_exact')}), "
        f"`token_f1={g1.get('token_f1_hit_rate')}`, "
        f"负控误报=`{g1.get('unrelated_false_positive_rate')}`"
    )
    g2_stats = (
        f"黑盒假0分=`{g2.get('v1_blackbox_fabricated_zeros')}`, "
        f"越权归因=`{g2.get('v1_blackbox_leaked_graybox_root_causes')}`; "
        f"灰盒解锁 Faithfulness=`{g2.get('v1_graybox_faithfulness_evaluated')}` 题"
    )
    g3_stats = (
        f"确定性断言=`{g3.get('assertion_exact_accuracy')}`, "
        f"症状一致率=`{g3.get('symptom_accuracy')}` "
        f"(7/7 覆盖={g3.get('all_seven_tags_covered')})"
    )
    rc_count = len(g4.get("detected_root_causes") or {})
    g4_stats = f"根因定位一致率=`{g4.get('accuracy')}` (覆盖 {rc_count} 类根因)"
    g5_fixed = (g5.get("summary") or {}).get("fixed_count")
    g5_stats = (
        f"Fixed=`{g5_fixed}`, Regressed=`{g5.get('regressed_keys')}`, "
        f"Persistent=`{g5.get('persistent_keys')}`, "
        f"Correctness Δ=`+{g5.get('correctness_delta')}`"
    )

    sample_desc = f"{total_cases} 题 × 3 个系统快照 = {total_samples} 次端到端样本"
    lines = [
        "# 28 · Phase 4 阶段 3：外部端到端金标与灵敏度验证报告",
        "",
        f"> 模式：`{mode_label}` | 模型：`{model_label}` | Prompt：`{prompt_ver}`",
        f"> 基准集：`rag_external_e2e_golden_v1.json`（{sample_desc}）",
        f"> 总体门禁结论：**{overall_badge}**",
        "",
        "## 1. 五大阶段 3 门禁汇总",
        "",
        "| 门禁项 | 实测指标 | 门槛 | 结论 |",
        "| --- | --- | --- | --- |",
        (
            f"| 1. 证据匹配灵敏度 | {g1_stats} | 提升 ≥ +0.40 且 负控误报=0 | "
            f"{'✅ PASS' if g1.get('passed') else '❌ FAIL'} |"
        ),
        (
            f"| 2. 结论边界诚实性 | {g2_stats} | 零伪造零越权 + 灰盒解锁 | "
            f"{'✅ PASS' if g2.get('passed') else '❌ FAIL'} |"
        ),
        (
            f"| 3. 黑盒症状与断言 | {g3_stats} | 断言=1.0, 症状 ≥ 0.85, 7类全覆盖 | "
            f"{'✅ PASS' if g3.get('passed') else '❌ FAIL'} |"
        ),
        (
            f"| 4. 灰盒根因定责 | {g4_stats} | 一致率 ≥ 0.80 且 ≥ 5 类根因 | "
            f"{'✅ PASS' if g4.get('passed') else '❌ FAIL'} |"
        ),
        (
            f"| 5. 纵向回归灵敏度 | {g5_stats} | Fixed≥5, 检出退化+顽固, Δ≥+0.20 | "
            f"{'✅ PASS' if g5.get('passed') else '❌ FAIL'} |"
        ),
        "",
        "## 2. 灰盒根因分布（v1_graybox）",
        "",
    ]
    for rc, cnt in sorted((g4.get("detected_root_causes") or {}).items()):
        lines.append(f"- `{rc}`：{cnt} 条")
    abst = g3.get("abstention_stats") or {}
    recall_cnt = f"{abst.get('abstain_correct')}/{abst.get('abstain_total')}"
    fp_cnt = f"{abst.get('false_abstention_count')}/{abst.get('answer_total')}"
    lines.extend(
        [
            "",
            "## 3. 黑盒拒答隔离统计（v1_blackbox）",
            "",
            f"- 拒答召回率：`{abst.get('abstention_recall')}` ({recall_cnt})",
            f"- 正常误拒率：`{abst.get('false_abstention_rate')}` ({fp_cnt})",
            f"- 剥离拒答后纯正常问答均分：`{abst.get('normal_answer_correctness_mean')}`",
            "",
            "## 4. 纵向复测探针通过率变化（v1_graybox → v2_remediated_graybox）",
            "",
            "| 探针类型 | v1 通过率 | v2 通过率 | Δ |",
            "| --- | --- | --- | --- |",
        ]
    )
    for probe, prow in sorted((g5.get("probe_deltas") or {}).items()):
        v1_r = prow.get("baseline_pass_rate")
        v2_r = prow.get("candidate_pass_rate")
        delta_r = prow.get("delta")
        lines.append(f"| `{probe}` | {v1_r} | {v2_r} | {delta_r} |")
    lines.append("")
    return "\n".join(lines)


__all__ = [
    "evaluate_external_e2e_benchmark",
    "load_external_e2e_benchmark",
    "render_external_e2e_report_md",
]
