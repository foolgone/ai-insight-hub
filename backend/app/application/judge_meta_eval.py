"""Judge 自检 / 元评测（Meta-Evaluation）纯函数核心（Phase 4 阶段 0）。

设计约束（AGENTS.md 分层规则）：
- 本模块处于 ``app/application`` 层，**仅依赖 Python 标准库**；
- 禁止依赖数据库、FastAPI、LLM 客户端或 ``app/services``；
- 负责加载与校验人工金标锚点集，并计算人机一致性（Pass/Fail 一致率、Cohen's kappa、MAE）、
  扰动缺陷敏感度、跨次重复稳定性、门禁判定与 Markdown 对比报告渲染。
"""
from __future__ import annotations

import json
import math
import statistics
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_PASS_THRESHOLD = 0.7
DEFAULT_MIN_PERTURBATION_DROP = 0.15


@dataclass(frozen=True)
class AnchorCase:
    """人工金标锚点样本。"""

    case_id: str
    category: str
    query: str
    answer: str
    gold_answer: str
    contexts: tuple[str, ...]
    expected_pass: bool
    expected_score_range: dict[str, tuple[float, float]] = field(default_factory=dict)
    human_target_score: dict[str, float] = field(default_factory=dict)
    perturbation_of: str | None = None
    perturbation_type: str | None = None
    expected_signals: dict[str, Any] = field(default_factory=dict)
    stability_subset: bool = False
    notes: str = ""


@dataclass(frozen=True)
class CaseMetricResult:
    """单题单指标的归一化运行结果，隔离于 ORM 与 Service 对象。"""

    metric_name: str
    status: str
    score: float | None = None
    details: Mapping[str, Any] = field(default_factory=dict)
    latency_ms: int = 0
    error_message: str | None = None
    invalid_reason: str | None = None
    skipped_reason: str | None = None


def _require_non_empty_str(raw: Mapping[str, Any], field_name: str, context: str) -> str:
    value = raw.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{context}: 必填字段 {field_name!r} 必须为非空字符串")
    return value.strip()


def _parse_score_ranges(raw: Any, context: str) -> dict[str, tuple[float, float]]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ValueError(f"{context}: expected_score_range 必须为对象")
    parsed: dict[str, tuple[float, float]] = {}
    for metric_name, bounds in raw.items():
        if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
            raise ValueError(f"{context}: expected_score_range[{metric_name!r}] 必须为二元数组")
        low, high = float(bounds[0]), float(bounds[1])
        if not (0.0 <= low <= high <= 1.0):
            raise ValueError(
                f"{context}: expected_score_range[{metric_name!r}] 区间非法 [{low}, {high}]"
            )
        parsed[str(metric_name)] = (low, high)
    return parsed


def _parse_target_scores(raw: Any, context: str) -> dict[str, float]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ValueError(f"{context}: human_target_score 必须为对象")
    parsed: dict[str, float] = {}
    for metric_name, score_val in raw.items():
        score = float(score_val)
        if not (0.0 <= score <= 1.0):
            raise ValueError(f"{context}: human_target_score[{metric_name!r}] 超出 [0, 1]")
        parsed[str(metric_name)] = score
    return parsed


def load_anchor_cases(path: Path) -> list[AnchorCase]:
    """从 JSON 文件加载并严格校验人工金标锚点集。"""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, Mapping):
        raw_cases = payload.get("cases")
    elif isinstance(payload, list):
        raw_cases = payload
    else:
        raise ValueError(f"锚点文件格式非法: {path}")

    if not isinstance(raw_cases, list) or not raw_cases:
        raise ValueError(f"锚点文件 cases 为空: {path}")

    cases: list[AnchorCase] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(raw_cases, start=1):
        if not isinstance(raw, Mapping):
            raise ValueError(f"锚点第 {index} 条必须为 JSON 对象")
        ctx = f"锚点[{index}]"
        case_id = _require_non_empty_str(raw, "case_id", ctx)
        if case_id in seen_ids:
            raise ValueError(f"重复的 case_id: {case_id}")
        seen_ids.add(case_id)

        raw_contexts = raw.get("contexts")
        if not isinstance(raw_contexts, list) or not raw_contexts:
            raise ValueError(f"{case_id}: contexts 必须为非空字符串数组")
        contexts = tuple(str(item).strip() for item in raw_contexts if str(item).strip())
        if not contexts:
            raise ValueError(f"{case_id}: contexts 不能为空")

        expected_pass = raw.get("expected_pass")
        if not isinstance(expected_pass, bool):
            raise ValueError(f"{case_id}: expected_pass 必须为布尔值")

        perturbation_of = raw.get("perturbation_of")
        perturbation_type = raw.get("perturbation_type")
        if perturbation_of is not None:
            if not isinstance(perturbation_of, str) or not perturbation_of.strip():
                raise ValueError(f"{case_id}: perturbation_of 必须为非空字符串")
            perturbation_of = perturbation_of.strip()
            if not isinstance(perturbation_type, str) or not perturbation_type.strip():
                raise ValueError(f"{case_id}: 配置了 perturbation_of 时必须提供 perturbation_type")
            perturbation_type = perturbation_type.strip()

        raw_signals = raw.get("expected_signals") or {}
        if not isinstance(raw_signals, Mapping):
            raise ValueError(f"{case_id}: expected_signals 必须为对象")

        cases.append(
            AnchorCase(
                case_id=case_id,
                category=_require_non_empty_str(raw, "category", case_id),
                query=_require_non_empty_str(raw, "query", case_id),
                answer=_require_non_empty_str(raw, "answer", case_id),
                gold_answer=_require_non_empty_str(raw, "gold_answer", case_id),
                contexts=contexts,
                expected_pass=expected_pass,
                expected_score_range=_parse_score_ranges(raw.get("expected_score_range"), case_id),
                human_target_score=_parse_target_scores(raw.get("human_target_score"), case_id),
                perturbation_of=perturbation_of,
                perturbation_type=perturbation_type,
                expected_signals=dict(raw_signals),
                stability_subset=bool(raw.get("stability_subset", False)),
                notes=str(raw.get("notes") or "").strip(),
            )
        )

    for case in cases:
        if case.perturbation_of is not None:
            if case.perturbation_of == case.case_id:
                raise ValueError(f"{case.case_id}: perturbation_of 不能指向自身")
            if case.perturbation_of not in seen_ids:
                raise ValueError(f"{case.case_id}: perturbation_of={case.perturbation_of!r} 不存在")
    return cases


def pass_fail_agreement(y_true: Sequence[bool], y_pred: Sequence[bool]) -> float:
    """二分类通过/不通过一致率。"""
    if len(y_true) != len(y_pred):
        raise ValueError("y_true 与 y_pred 长度必须一致")
    if not y_true:
        return 0.0
    matches = sum(1 for truth, pred in zip(y_true, y_pred) if bool(truth) is bool(pred))
    return round(matches / len(y_true), 6)


def cohens_kappa(y_true: Sequence[bool], y_pred: Sequence[bool]) -> float:
    """计算二分类 Cohen's kappa；当随机期望一致率 pe == 1.0 时处理退化边界。"""
    if len(y_true) != len(y_pred):
        raise ValueError("y_true 与 y_pred 长度必须一致")
    total = len(y_true)
    if total == 0:
        return 0.0

    tp = sum(1 for t, p in zip(y_true, y_pred) if t and p)
    fp = sum(1 for t, p in zip(y_true, y_pred) if not t and p)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t and not p)
    tn = sum(1 for t, p in zip(y_true, y_pred) if not t and not p)

    po = (tp + tn) / total
    p_true_pos = (tp + fn) / total
    p_pred_pos = (tp + fp) / total
    p_true_neg = (tn + fp) / total
    p_pred_neg = (tn + fn) / total
    pe = p_true_pos * p_pred_pos + p_true_neg * p_pred_neg

    if math.isclose(pe, 1.0, abs_tol=1e-12):
        return 1.0 if math.isclose(po, 1.0, abs_tol=1e-12) else 0.0
    return round((po - pe) / (1.0 - pe), 6)


def mae(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    """平均绝对误差（MAE）。"""
    if len(y_true) != len(y_pred):
        raise ValueError("y_true 与 y_pred 长度必须一致")
    if not y_true:
        return 0.0
    total_err = sum(abs(float(t) - float(p)) for t, p in zip(y_true, y_pred))
    return round(total_err / len(y_true), 6)


def _extract_signal_flags(
    case_results: Mapping[str, CaseMetricResult],
) -> dict[str, bool]:
    """从各指标结果中提取与缺陷检出相关的可观测信号。"""
    corr = case_results.get("answer_correctness")
    corr_details = corr.details if corr is not None else {}
    wrong_facts = list(corr_details.get("wrong_facts") or [])
    missing_points = list(corr_details.get("missing_points") or [])

    faith = case_results.get("faithfulness")
    faith_details = faith.details if faith is not None else {}
    claims = list(faith_details.get("claims") or [])

    has_contradiction = any(bool(claim.get("is_contradictory")) for claim in claims)
    has_unfaithful_claim = any(
        claim.get("support_status") in {"unsupported", "insufficient_evidence"}
        or claim.get("supported") is False
        for claim in claims
    )
    if faith is not None and faith.status == "evaluated" and (faith.score or 0.0) < 0.999:
        has_unfaithful_claim = True

    return {
        "wrong_facts_non_empty": len(wrong_facts) > 0,
        "missing_points_non_empty": len(missing_points) > 0,
        "has_contradiction": has_contradiction,
        "has_unfaithful_claim": has_unfaithful_claim,
    }


def _expected_metrics_of(cases: Sequence[AnchorCase]) -> list[str]:
    ordered: list[str] = []
    for preferred in (
        "answer_correctness",
        "answer_relevancy",
        "faithfulness",
        "faithfulness_strict",
    ):
        if any(
            preferred in case.expected_score_range or preferred in case.human_target_score
            for case in cases
        ):
            ordered.append(preferred)
    for case in cases:
        for metric_name in (*case.expected_score_range.keys(), *case.human_target_score.keys()):
            if metric_name not in ordered:
                ordered.append(metric_name)
    return ordered


def evaluate_calibration(
    cases: Sequence[AnchorCase],
    results_by_case: Mapping[str, Mapping[str, CaseMetricResult]],
    *,
    pass_threshold: float = DEFAULT_PASS_THRESHOLD,
) -> dict[str, Any]:
    """计算人机校准指标：各指标 MAE、预期区间命中率，以及 answer_correctness 二分类一致率与 Kappa。"""
    metrics_summary: dict[str, Any] = {}
    all_metrics = set(_expected_metrics_of(cases))
    for case_results in results_by_case.values():
        all_metrics.update(case_results.keys())

    ordered_metrics = [
        m
        for m in ("answer_correctness", "answer_relevancy", "faithfulness", "faithfulness_strict")
        if m in all_metrics
    ] + sorted(
        all_metrics
        - {"answer_correctness", "answer_relevancy", "faithfulness", "faithfulness_strict"}
    )

    for metric_name in ordered_metrics:
        evaluated_count = 0
        skipped_count = 0
        invalid_count = 0
        failed_count = 0
        in_range_hits = 0
        range_total = 0
        target_y_true: list[float] = []
        target_y_pred: list[float] = []

        for case in cases:
            res = results_by_case.get(case.case_id, {}).get(metric_name)
            if res is None:
                continue
            if res.status == "evaluated" and res.score is not None:
                evaluated_count += 1
                score = float(res.score)
                bounds = case.expected_score_range.get(metric_name)
                if bounds is not None:
                    range_total += 1
                    if bounds[0] <= score <= bounds[1]:
                        in_range_hits += 1
                target = case.human_target_score.get(metric_name)
                if target is not None:
                    target_y_true.append(float(target))
                    target_y_pred.append(score)
            elif res.status == "skipped":
                skipped_count += 1
            elif res.status == "invalid":
                invalid_count += 1
            else:
                failed_count += 1

        total_seen = evaluated_count + skipped_count + invalid_count + failed_count
        metrics_summary[metric_name] = {
            "total": total_seen,
            "evaluated_count": evaluated_count,
            "skipped_count": skipped_count,
            "invalid_count": invalid_count,
            "failed_count": failed_count,
            "invalid_rate": round(invalid_count / total_seen, 6) if total_seen else 0.0,
            "mae": mae(target_y_true, target_y_pred) if target_y_true else None,
            "mae_sample_count": len(target_y_true),
            "in_range_rate": round(in_range_hits / range_total, 6) if range_total else None,
            "in_range_hits": in_range_hits,
            "in_range_total": range_total,
        }

    # answer_correctness 作为 Pass/Fail 主判据的人机一致性
    pf_truth: list[bool] = []
    pf_pred: list[bool] = []
    false_positives: list[dict[str, Any]] = []
    false_negatives: list[dict[str, Any]] = []
    by_category: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "total": 0,
            "evaluated": 0,
            "pass_fail_matches": 0,
            "in_range_hits": 0,
            "in_range_total": 0,
            "target_true": [],
            "target_pred": [],
        }
    )

    for case in cases:
        cat_bucket = by_category[case.category]
        cat_bucket["total"] += 1
        corr = results_by_case.get(case.case_id, {}).get("answer_correctness")
        if corr is None or corr.status != "evaluated" or corr.score is None:
            continue
        cat_bucket["evaluated"] += 1
        score = float(corr.score)
        pred_pass = score >= pass_threshold
        pf_truth.append(case.expected_pass)
        pf_pred.append(pred_pass)

        if pred_pass is case.expected_pass:
            cat_bucket["pass_fail_matches"] += 1
        elif pred_pass and not case.expected_pass:
            false_positives.append(
                {
                    "case_id": case.case_id,
                    "category": case.category,
                    "score": score,
                    "expected_pass": case.expected_pass,
                    "pred_pass": pred_pass,
                    "reason": str(corr.details.get("reason") or ""),
                }
            )
        else:
            false_negatives.append(
                {
                    "case_id": case.case_id,
                    "category": case.category,
                    "score": score,
                    "expected_pass": case.expected_pass,
                    "pred_pass": pred_pass,
                    "reason": str(corr.details.get("reason") or ""),
                }
            )

        bounds = case.expected_score_range.get("answer_correctness")
        if bounds is not None:
            cat_bucket["in_range_total"] += 1
            if bounds[0] <= score <= bounds[1]:
                cat_bucket["in_range_hits"] += 1
        target = case.human_target_score.get("answer_correctness")
        if target is not None:
            cat_bucket["target_true"].append(float(target))
            cat_bucket["target_pred"].append(score)

    category_summary: dict[str, Any] = {}
    for category, bucket in by_category.items():
        ev = bucket["evaluated"]
        rt = bucket["in_range_total"]
        category_summary[category] = {
            "total": bucket["total"],
            "evaluated": ev,
            "pass_fail_agreement": (round(bucket["pass_fail_matches"] / ev, 6) if ev else None),
            "in_range_rate": round(bucket["in_range_hits"] / rt, 6) if rt else None,
            "mae": (
                mae(bucket["target_true"], bucket["target_pred"]) if bucket["target_true"] else None
            ),
        }

    if "answer_correctness" in metrics_summary:
        metrics_summary["answer_correctness"].update(
            {
                "pass_threshold": pass_threshold,
                "pass_fail_sample_count": len(pf_truth),
                "pass_fail_agreement": (
                    pass_fail_agreement(pf_truth, pf_pred) if pf_truth else None
                ),
                "cohens_kappa": cohens_kappa(pf_truth, pf_pred) if pf_truth else None,
                "false_positive_count": len(false_positives),
                "false_negative_count": len(false_negatives),
                "false_positives": false_positives,
                "false_negatives": false_negatives,
            }
        )

    return {
        "pass_threshold": pass_threshold,
        "metrics": metrics_summary,
        "by_category": category_summary,
    }


def evaluate_perturbations(
    cases: Sequence[AnchorCase],
    results_by_case: Mapping[str, Mapping[str, CaseMetricResult]],
    *,
    min_drop: float = DEFAULT_MIN_PERTURBATION_DROP,
) -> dict[str, Any]:
    """评估缺陷注入敏感度：对比扰动样本与基准样本的分数下降与关键信号检出。"""
    perturbed_cases = [case for case in cases if case.perturbation_of is not None]
    pairs: list[dict[str, Any]] = []
    by_type: dict[str, dict[str, int]] = defaultdict(
        lambda: {
            "total": 0,
            "comparable": 0,
            "strict_drops": 0,
            "min_drops": 0,
            "signal_total": 0,
            "signal_detected": 0,
        }
    )

    comparable_count = 0
    strict_drop_count = 0
    min_drop_count = 0
    signal_total = 0
    signal_detected_count = 0

    for case in perturbed_cases:
        base_id = case.perturbation_of or ""
        ptype = case.perturbation_type or "unknown"
        type_bucket = by_type[ptype]
        type_bucket["total"] += 1

        base_res = results_by_case.get(base_id, {}).get("answer_correctness")
        pert_results = results_by_case.get(case.case_id, {})
        pert_res = pert_results.get("answer_correctness")

        base_score = (
            float(base_res.score)
            if base_res is not None
            and base_res.status == "evaluated"
            and base_res.score is not None
            else None
        )
        pert_score = (
            float(pert_res.score)
            if pert_res is not None
            and pert_res.status == "evaluated"
            and pert_res.score is not None
            else None
        )

        drop: float | None = None
        strict_drop = False
        meets_min_drop = False
        if base_score is not None and pert_score is not None:
            comparable_count += 1
            type_bucket["comparable"] += 1
            drop = round(base_score - pert_score, 6)
            strict_drop = pert_score < base_score
            meets_min_drop = drop >= min_drop
            if strict_drop:
                strict_drop_count += 1
                type_bucket["strict_drops"] += 1
            if meets_min_drop:
                min_drop_count += 1
                type_bucket["min_drops"] += 1

        # 关键信号检查
        observed_signals = _extract_signal_flags(pert_results)
        expected_signal_keys = [key for key, expected in case.expected_signals.items() if expected]
        signal_ok: bool | None = None
        if expected_signal_keys:
            signal_total += 1
            type_bucket["signal_total"] += 1
            # 只要满足其中要求检测的核心信号（如全部要求的布尔信号都命中）即视为检出
            signal_ok = all(observed_signals.get(key, False) for key in expected_signal_keys)
            if signal_ok:
                signal_detected_count += 1
                type_bucket["signal_detected"] += 1

        pairs.append(
            {
                "case_id": case.case_id,
                "base_case_id": base_id,
                "perturbation_type": ptype,
                "base_score": base_score,
                "perturbed_score": pert_score,
                "drop": drop,
                "strict_drop": strict_drop,
                "meets_min_drop": meets_min_drop,
                "expected_signals": expected_signal_keys,
                "observed_signals": observed_signals,
                "signal_detected": signal_ok,
            }
        )

    type_summary: dict[str, Any] = {}
    for ptype, bucket in by_type.items():
        comp = bucket["comparable"]
        sig_tot = bucket["signal_total"]
        type_summary[ptype] = {
            "total": bucket["total"],
            "comparable": comp,
            "strict_drop_rate": round(bucket["strict_drops"] / comp, 6) if comp else None,
            "min_drop_rate": round(bucket["min_drops"] / comp, 6) if comp else None,
            "signal_detection_rate": (
                round(bucket["signal_detected"] / sig_tot, 6) if sig_tot else None
            ),
        }

    return {
        "total_perturbations": len(perturbed_cases),
        "comparable_count": comparable_count,
        "min_drop_threshold": min_drop,
        "strict_drop_rate": (
            round(strict_drop_count / comparable_count, 6) if comparable_count else 0.0
        ),
        "min_drop_rate": (round(min_drop_count / comparable_count, 6) if comparable_count else 0.0),
        "signal_total": signal_total,
        "signal_detection_rate": (
            round(signal_detected_count / signal_total, 6) if signal_total else None
        ),
        "by_type": type_summary,
        "pairs": pairs,
    }


def evaluate_stability(
    repeat_runs: Sequence[Mapping[str, Mapping[str, CaseMetricResult]]],
    *,
    pass_threshold: float = DEFAULT_PASS_THRESHOLD,
) -> dict[str, Any]:
    """评估同一题多次重复运行的得分标准差与 Pass/Fail 翻转率。"""
    if len(repeat_runs) < 2:
        raise ValueError("稳定性评估至少需要 2 轮运行结果")

    case_ids: list[str] = []
    seen: set[str] = set()
    metrics_seen: set[str] = set()
    for run_map in repeat_runs:
        for cid, metric_map in run_map.items():
            if cid not in seen:
                seen.add(cid)
                case_ids.append(cid)
            metrics_seen.update(metric_map.keys())

    ordered_metrics = [
        m
        for m in ("answer_correctness", "answer_relevancy", "faithfulness", "faithfulness_strict")
        if m in metrics_seen
    ] + sorted(
        metrics_seen
        - {"answer_correctness", "answer_relevancy", "faithfulness", "faithfulness_strict"}
    )

    metrics_summary: dict[str, Any] = {}
    for metric_name in ordered_metrics:
        stdevs: list[float] = []
        flip_count = 0
        valid_case_count = 0
        per_case: list[dict[str, Any]] = []

        for cid in case_ids:
            scores: list[float] = []
            for run_map in repeat_runs:
                res = run_map.get(cid, {}).get(metric_name)
                if res is not None and res.status == "evaluated" and res.score is not None:
                    scores.append(float(res.score))
            if len(scores) < 2:
                continue
            valid_case_count += 1
            sd = round(statistics.stdev(scores), 6)
            stdevs.append(sd)
            decisions = {score >= pass_threshold for score in scores}
            flipped = len(decisions) > 1
            if flipped:
                flip_count += 1
            per_case.append(
                {
                    "case_id": cid,
                    "scores": scores,
                    "stdev": sd,
                    "flipped": flipped,
                }
            )

        metrics_summary[metric_name] = {
            "sample_count": valid_case_count,
            "mean_stdev": round(sum(stdevs) / len(stdevs), 6) if stdevs else None,
            "max_stdev": round(max(stdevs), 6) if stdevs else None,
            "pass_fail_flip_count": flip_count,
            "pass_fail_flip_rate": (
                round(flip_count / valid_case_count, 6) if valid_case_count else None
            ),
            "per_case": per_case,
        }

    return {
        "repeats": len(repeat_runs),
        "case_count": len(case_ids),
        "pass_threshold": pass_threshold,
        "metrics": metrics_summary,
    }


def check_meta_eval_gates(
    calibration: Mapping[str, Any],
    perturbations: Mapping[str, Any],
    stability: Mapping[str, Any],
) -> dict[str, Any]:
    """对照 Phase 4 方案第 5.2 节门槛检验是否放行。"""
    corr = (calibration.get("metrics") or {}).get("answer_correctness") or {}
    stab_corr = (stability.get("metrics") or {}).get("answer_correctness") or {}

    agreement = corr.get("pass_fail_agreement")
    corr_mae = corr.get("mae")
    strict_drop_rate = perturbations.get("strict_drop_rate")
    min_drop_rate = perturbations.get("min_drop_rate")
    signal_rate = perturbations.get("signal_detection_rate")
    mean_stdev = stab_corr.get("mean_stdev")
    flip_rate = stab_corr.get("pass_fail_flip_rate")

    checks = {
        "human_agreement": {
            "actual": agreement,
            "threshold": ">= 0.80",
            "kappa": corr.get("cohens_kappa"),
            "passed": agreement is not None and float(agreement) >= 0.80,
        },
        "human_mae": {
            "actual": corr_mae,
            "threshold": "<= 0.12",
            "passed": corr_mae is not None and float(corr_mae) <= 0.12,
        },
        "perturbation_monotonic_drop": {
            "actual_strict": strict_drop_rate,
            "actual_min_drop": min_drop_rate,
            "threshold": ">= 0.90",
            "passed": (
                strict_drop_rate is not None
                and min_drop_rate is not None
                and float(strict_drop_rate) >= 0.90
                and float(min_drop_rate) >= 0.90
            ),
        },
        "perturbation_signal_detection": {
            "actual": signal_rate,
            "threshold": ">= 0.90",
            "passed": signal_rate is not None and float(signal_rate) >= 0.90,
        },
        "stability_stdev": {
            "actual": mean_stdev,
            "threshold": "< 0.05",
            "passed": mean_stdev is not None and float(mean_stdev) < 0.05,
        },
        "stability_flip_rate": {
            "actual": flip_rate,
            "threshold": "< 0.03",
            "passed": flip_rate is not None and float(flip_rate) < 0.03,
        },
    }
    return {
        "overall_passed": all(bool(item["passed"]) for item in checks.values()),
        "checks": checks,
    }


def _fmt(value: float | None, digits: int = 4) -> str:
    if value is None:
        return "-"
    return f"{value:.{digits}f}"


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value * 100:.1f}%"


def render_markdown_report(
    meta: Mapping[str, Any],
    version_reports: Sequence[Mapping[str, Any]],
) -> str:
    """渲染 Phase 4 阶段 0 Judge 自检与定标中文对比报告。"""
    lines: list[str] = [
        "# 27 · Phase 4 阶段 0：Judge 自检与定标报告",
        "",
        f"> 生成时间：{meta.get('generated_at', '')}",
        f"> 模型：`{meta.get('model', '')}` | 锚点集：`{meta.get('anchors_path', '')}`"
        f"（共 {meta.get('anchor_count', 0)} 题，稳定性子集 "
        f"{meta.get('stability_subset_count', 0)} 题 × {meta.get('stability_repeats', 3)} 轮）",
        "",
        "---",
        "",
        "## 1. 门禁总览对比",
        "",
        "| 检项 | 放行门槛 | " + " | ".join(f"`{rep['version']}`" for rep in version_reports) + " |",
        "| --- | --- | " + " | ".join("---" for _ in version_reports) + " |",
    ]

    gate_labels = [
        ("human_agreement", "人机 Pass/Fail 一致率"),
        ("human_mae", "Answer Correctness MAE"),
        ("perturbation_monotonic_drop", "扰动单调降分率（≥0.15）"),
        ("perturbation_signal_detection", "扰动缺陷信号检出率"),
        ("stability_stdev", "3 次重复均值标准差"),
        ("stability_flip_rate", "3 次重复 Pass/Fail 翻转率"),
    ]
    for key, label in gate_labels:
        row = [label]
        threshold_txt = ""
        cells: list[str] = []
        for rep in version_reports:
            check = (rep.get("gates") or {}).get("checks", {}).get(key, {})
            threshold_txt = str(check.get("threshold") or "-")
            mark = "✅" if check.get("passed") else "❌"
            if key == "human_agreement":
                val = f"{_fmt_pct(check.get('actual'))} (κ={_fmt(check.get('kappa'), 3)})"
            elif key == "perturbation_monotonic_drop":
                val = (
                    f"{_fmt_pct(check.get('actual_min_drop'))} "
                    f"(严格下降 {_fmt_pct(check.get('actual_strict'))})"
                )
            elif key in ("perturbation_signal_detection", "stability_flip_rate"):
                val = _fmt_pct(check.get("actual"))
            else:
                val = _fmt(check.get("actual"), 4)
            cells.append(f"{mark} {val}")
        row.append(threshold_txt)
        row.extend(cells)
        lines.append("| " + " | ".join(row) + " |")

    overall_row = ["**总体结论**", "全部达标"] + [
        ("✅ **PASS**" if (rep.get("gates") or {}).get("overall_passed") else "❌ **FAIL**")
        for rep in version_reports
    ]
    lines.append("| " + " | ".join(overall_row) + " |")

    lines.extend(["", "---", "", "## 2. 各版本分指标表现与运行成本"])
    for rep in version_reports:
        ver = rep["version"]
        cal_metrics = (rep.get("calibration") or {}).get("metrics") or {}
        stab_metrics = (rep.get("stability") or {}).get("metrics") or {}
        pert = rep.get("perturbations") or {}
        usage = rep.get("usage") or {}

        lines.extend(
            [
                "",
                f"### 2.{version_reports.index(rep) + 1} `{ver}`",
                "",
                f"- 总耗时：`{usage.get('elapsed_seconds', 0):.1f}s` | "
                f"输入 Token：`{usage.get('input_tokens', 0)}` | "
                f"输出 Token：`{usage.get('output_tokens', 0)}`",
                "",
                "| 指标 | Evaluated | Skipped | Invalid | Failed | MAE | 区间命中率 | 重复 StdDev |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for metric_name, stats in cal_metrics.items():
            sd = (stab_metrics.get(metric_name) or {}).get("mean_stdev")
            hit_str = (
                f"{_fmt_pct(stats.get('in_range_rate'))} "
                f"({stats['in_range_hits']}/{stats['in_range_total']})"
            )
            lines.append(
                f"| `{metric_name}` | {stats['evaluated_count']} | {stats['skipped_count']} | "
                f"{stats['invalid_count']} | {stats['failed_count']} | {_fmt(stats.get('mae'))} | "
                f"{hit_str} | {_fmt(sd, 4)} |"
            )

        # 按类别明细
        by_cat = (rep.get("calibration") or {}).get("by_category") or {}
        lines.extend(
            [
                "",
                "#### 按样本类别校准表现（`answer_correctness`）",
                "",
                "| 类别 | 样本数 | Pass/Fail 一致率 | 区间命中率 | MAE |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for cat, cat_stats in by_cat.items():
            lines.append(
                f"| `{cat}` | {cat_stats['total']} | "
                f"{_fmt_pct(cat_stats.get('pass_fail_agreement'))} | "
                f"{_fmt_pct(cat_stats.get('in_range_rate'))} | "
                f"{_fmt(cat_stats.get('mae'))} |"
            )

        # 按扰动类型明细
        by_ptype = pert.get("by_type") or {}
        if by_ptype:
            lines.extend(
                [
                    "",
                    "#### 按扰动类型敏感度",
                    "",
                    "| 扰动类型 | 对数 | 严格下降率 | 降幅≥0.15 率 | 缺陷信号检出率 |",
                    "| --- | --- | --- | --- | --- |",
                ]
            )
            for ptype, pstats in by_ptype.items():
                lines.append(
                    f"| `{ptype}` | {pstats['total']} | "
                    f"{_fmt_pct(pstats.get('strict_drop_rate'))} | "
                    f"{_fmt_pct(pstats.get('min_drop_rate'))} | "
                    f"{_fmt_pct(pstats.get('signal_detection_rate'))} |"
                )

        # 误判明细
        corr_stats = cal_metrics.get("answer_correctness") or {}
        mismatches = list(corr_stats.get("false_positives") or []) + list(
            corr_stats.get("false_negatives") or []
        )
        if mismatches:
            lines.extend(["", "#### Pass/Fail 误判样本明细", ""])
            for item in mismatches:
                lines.append(
                    f"- **{item['case_id']}** (`{item['category']}`): "
                    f"score={item['score']:.3f}, expected_pass={item['expected_pass']}, "
                    f"pred_pass={item['pred_pass']} — {item['reason']}"
                )

    lines.extend(["", "---", "", "## 3. 定标结论与后续建议", ""])
    v125 = next((r for r in version_reports if r["version"] == "v1.2.5"), None)
    v100 = next((r for r in version_reports if r["version"] == "v1.0.0"), None)
    if v125 and (v125.get("gates") or {}).get("overall_passed"):
        lines.append("- `v1.2.5` 通过全部 6 项阶段 0 自检门禁，建议在后续阶段将其设为平台默认 `RAG_JUDGE_PROMPT_VERSION`。")
    elif v125:
        lines.append("- `v1.2.5` 存在未达标检项，请结合上方误判/扰动明细先行校准 Prompt 或阈值，再决定默认版本切换。")
    if v100 and v125:
        c100 = ((v100.get("calibration") or {}).get("metrics") or {}).get(
            "answer_correctness"
        ) or {}
        c125 = ((v125.get("calibration") or {}).get("metrics") or {}).get(
            "answer_correctness"
        ) or {}
        lines.append(
            f"- 版本对比：`v1.0.0` 一致率={_fmt_pct(c100.get('pass_fail_agreement'))}, "
            f"MAE={_fmt(c100.get('mae'))}；`v1.2.5` 一致率="
            f"{_fmt_pct(c125.get('pass_fail_agreement'))}, MAE={_fmt(c125.get('mae'))}。"
        )
    lines.append("")
    return "\n".join(lines)


__all__ = [
    "AnchorCase",
    "CaseMetricResult",
    "DEFAULT_MIN_PERTURBATION_DROP",
    "DEFAULT_PASS_THRESHOLD",
    "check_meta_eval_gates",
    "cohens_kappa",
    "evaluate_calibration",
    "evaluate_perturbations",
    "evaluate_stability",
    "load_anchor_cases",
    "mae",
    "pass_fail_agreement",
    "render_markdown_report",
]
