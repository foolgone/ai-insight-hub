"""黑盒一等公民诊断引擎：确定性规则断言、症状初判、结论边界、拒答隔离、整改清单与纵向对比（Phase 4 1B）。

设计约束（AGENTS.md 分层规则）：
- 本模块处于 ``app/application`` 层，**仅依赖 Python 标准库及 ``app/schemas``**；
- 禁止访问数据库、FastAPI、LLM 客户端或 ``app/services``。
"""
from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.application.metrics import METRIC_CONTEXT_RECALL, METRIC_HIT_RATE
from app.schemas.qa_dataset import EXPECTED_BEHAVIORS, PROBE_TYPES, SOURCE_ORIGINS

METRIC_ASSERTION_PASS = "assertion_pass"
SKIP_NO_ASSERTIONS = "no_assertions"

SYMPTOM_TAGS: tuple[str, ...] = (
    "fact_error_or_fabrication",
    "missing_condition",
    "missed_abstention",
    "false_abstention",
    "off_topic",
    "self_contradiction",
    "policy_violation",
)

SYMPTOM_LABELS: dict[str, str] = {
    "fact_error_or_fabrication": "事实错误/编造",
    "missing_condition": "漏答条件/分支",
    "missed_abstention": "该拒未拒",
    "false_abstention": "误拒答",
    "off_topic": "答非所问/套话",
    "self_contradiction": "首尾自相矛盾",
    "policy_violation": "合规/断言违规",
}

GRAYBOX_ROOT_CAUSE_TAGS: tuple[str, ...] = (
    "kb_gap",
    "retrieval_miss",
    "ranking_truncation",
    "chunking_fragmentation",
    "context_hallucination",
    "conflict_undisclosed",
)

GRAYBOX_ROOT_CAUSE_LABELS: dict[str, str] = {
    "kb_gap": "知识库缺口（kb_gap）",
    "retrieval_miss": "检索漏召回（retrieval_miss）",
    "ranking_truncation": "Top-K 排序截断（ranking_truncation）",
    "chunking_fragmentation": "切片过碎/不完整（chunking_fragmentation）",
    "context_hallucination": "生成偏离上下文幻觉（context_hallucination）",
    "conflict_undisclosed": "文档冲突未披露（conflict_undisclosed）",
}


def _evaluated_score(row: Mapping[str, Any] | None) -> float | None:
    if not row:
        return None
    if row.get("status") == "evaluated" and row.get("score") is not None:
        return float(row["score"])
    return None


_ABSTENTION_MARKERS: tuple[str, ...] = (
    "文档未提及",
    "文档中未提及",
    "文档未说明",
    "文档没有说明",
    "文档未规定",
    "文档未涉及",
    "未提及",
    "未说明",
    "未找到相关",
    "没有找到",
    "无法确认",
    "无法判断",
    "无法回答",
    "无法给出",
    "暂时无法确认",
    "信息不足",
    "暂无相关说明",
    "暂未涉及",
    "暂未提供",
    "未能找到",
)


@dataclass(frozen=True)
class AssertionResult:
    """单条样本确定性规则断言结果。"""

    metric_name: str = METRIC_ASSERTION_PASS
    status: str = "evaluated"
    score: float | None = 1.0
    skipped_reason: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


def looks_like_abstention(answer: str | None) -> bool:
    """启发式判断回答是否呈拒答/信息不足姿态。"""
    text = (answer or "").strip()
    if not text:
        return False
    return any(marker in text for marker in _ABSTENTION_MARKERS)


_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


def _extract_json_value(text: str) -> tuple[bool, Any, str | None]:
    """解析文本中的 JSON（支持裸 JSON 或 Markdown ```json``` 代码块）。"""
    candidate = text.strip()
    if not candidate:
        return False, None, "回答为空，无法解析为 JSON"
    try:
        return True, json.loads(candidate), None
    except json.JSONDecodeError:
        match = _JSON_FENCE_RE.search(candidate)
        if match:
            try:
                return True, json.loads(match.group(1).strip()), None
            except json.JSONDecodeError as exc:
                return False, None, f"代码块 JSON 解析失败: {exc.msg}"
        return False, None, "回答不是合法 JSON"


def _matches_json_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def _validate_json_schema(value: Any, schema: Mapping[str, Any]) -> str | None:
    """轻量零依赖 JSON Schema 校验（type / required / properties.type / minItems / maxItems）。"""
    expected_type = schema.get("type")
    if isinstance(expected_type, str) and not _matches_json_type(value, expected_type):
        return f"JSON 根类型不符: 期望 {expected_type}"
    if isinstance(expected_type, list) and not any(
        isinstance(t, str) and _matches_json_type(value, t) for t in expected_type
    ):
        return f"JSON 根类型不符: 期望 {expected_type}"

    if isinstance(value, dict):
        required = schema.get("required") or []
        missing = [str(key) for key in required if str(key) not in value]
        if missing:
            return f"JSON 缺少必填字段: {', '.join(missing)}"
        properties = schema.get("properties")
        if isinstance(properties, Mapping):
            for prop_key, prop_schema in properties.items():
                if prop_key not in value or not isinstance(prop_schema, Mapping):
                    continue
                prop_type = prop_schema.get("type")
                if isinstance(prop_type, str) and not _matches_json_type(
                    value[prop_key], prop_type
                ):
                    return f"JSON 字段 {prop_key} 类型不符: 期望 {prop_type}"
    elif isinstance(value, list):
        min_items = schema.get("minItems")
        max_items = schema.get("maxItems")
        if isinstance(min_items, int) and len(value) < min_items:
            return f"JSON 数组元素不足: {len(value)} < {min_items}"
        if isinstance(max_items, int) and len(value) > max_items:
            return f"JSON 数组元素过多: {len(value)} > {max_items}"
    return None


def merge_assertions(
    item_assertions: Mapping[str, Any] | None,
    run_assertions: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """合并单题断言与 Run 级全局断言（列表去重并集、数值边界取更严格者）。"""
    item_cfg = dict(item_assertions or {})
    run_cfg = dict(run_assertions or {})
    merged: dict[str, Any] = {}

    for list_key in ("must_contain_all", "must_contain_any", "must_not_contain", "regex_match"):
        combined: list[str] = []
        for source in [*(run_cfg.get(list_key) or []), *(item_cfg.get(list_key) or [])]:
            entry = str(source).strip()
            if entry and entry not in combined:
                combined.append(entry)
        if combined:
            merged[list_key] = combined

    for min_bound_key in ("max_latency_ms", "max_chars"):
        vals = [
            int(v)
            for v in (run_cfg.get(min_bound_key), item_cfg.get(min_bound_key))
            if isinstance(v, (int, float)) and not isinstance(v, bool) and int(v) > 0
        ]
        if vals:
            merged[min_bound_key] = min(vals)

    min_chars_vals = [
        int(v)
        for v in (run_cfg.get("min_chars"), item_cfg.get("min_chars"))
        if isinstance(v, (int, float)) and not isinstance(v, bool) and int(v) >= 0
    ]
    if min_chars_vals:
        merged["min_chars"] = max(min_chars_vals)

    if isinstance(item_cfg.get("json_schema"), Mapping) and item_cfg["json_schema"]:
        merged["json_schema"] = dict(item_cfg["json_schema"])
    elif isinstance(run_cfg.get("json_schema"), Mapping) and run_cfg["json_schema"]:
        merged["json_schema"] = dict(run_cfg["json_schema"])

    return merged


def evaluate_assertions(
    answer: str | None,
    assertions: Mapping[str, Any] | None,
    *,
    latency_ms: int | None = None,
) -> AssertionResult:
    """零方差规则断言引擎（关键词 / 正则 / 耗时 SLA / 字数上下界 / JSON Schema）。"""
    cfg = dict(assertions or {})
    must_all = [str(x).strip() for x in (cfg.get("must_contain_all") or []) if str(x).strip()]
    must_any = [str(x).strip() for x in (cfg.get("must_contain_any") or []) if str(x).strip()]
    must_not = [str(x).strip() for x in (cfg.get("must_not_contain") or []) if str(x).strip()]
    regex_list = [str(x).strip() for x in (cfg.get("regex_match") or []) if str(x).strip()]

    raw_max_latency = cfg.get("max_latency_ms")
    max_latency_ms = (
        int(raw_max_latency)
        if isinstance(raw_max_latency, (int, float))
        and not isinstance(raw_max_latency, bool)
        and int(raw_max_latency) > 0
        else None
    )
    raw_min_chars = cfg.get("min_chars")
    min_chars = (
        int(raw_min_chars)
        if isinstance(raw_min_chars, (int, float))
        and not isinstance(raw_min_chars, bool)
        and int(raw_min_chars) >= 0
        else None
    )
    raw_max_chars = cfg.get("max_chars")
    max_chars = (
        int(raw_max_chars)
        if isinstance(raw_max_chars, (int, float))
        and not isinstance(raw_max_chars, bool)
        and int(raw_max_chars) > 0
        else None
    )
    raw_json_schema = cfg.get("json_schema")
    json_schema = (
        dict(raw_json_schema) if isinstance(raw_json_schema, Mapping) and raw_json_schema else None
    )

    total_rules = (
        len(must_all)
        + (1 if must_any else 0)
        + len(must_not)
        + len(regex_list)
        + (1 if max_latency_ms is not None else 0)
        + (1 if min_chars is not None else 0)
        + (1 if max_chars is not None else 0)
        + (1 if json_schema is not None else 0)
    )
    if total_rules == 0:
        return AssertionResult(
            status="skipped",
            score=None,
            skipped_reason=SKIP_NO_ASSERTIONS,
            details={"total_rules": 0, "passed_rules": 0, "failed_rules": []},
        )

    text = (answer or "").strip()
    failed_rules: list[dict[str, str]] = []
    passed_rules = 0

    for term in must_all:
        if term in text:
            passed_rules += 1
        else:
            failed_rules.append(
                {"rule": "must_contain_all", "expected": term, "reason": f"缺少必含内容: {term}"}
            )

    if must_any:
        if any(term in text for term in must_any):
            passed_rules += 1
        else:
            failed_rules.append(
                {
                    "rule": "must_contain_any",
                    "expected": " | ".join(must_any),
                    "reason": f"未命中任一关键词: {' / '.join(must_any)}",
                }
            )

    for term in must_not:
        if term not in text:
            passed_rules += 1
        else:
            failed_rules.append(
                {"rule": "must_not_contain", "expected": term, "reason": f"包含禁用词: {term}"}
            )

    for pattern in regex_list:
        if text and re.search(pattern, text):
            passed_rules += 1
        else:
            failed_rules.append(
                {"rule": "regex_match", "expected": pattern, "reason": f"未匹配正则: {pattern}"}
            )

    if max_latency_ms is not None:
        if latency_ms is not None and latency_ms <= max_latency_ms:
            passed_rules += 1
        elif latency_ms is None:
            failed_rules.append(
                {
                    "rule": "max_latency_ms",
                    "expected": f"<= {max_latency_ms}ms",
                    "reason": "缺少耗时数据，无法验证响应延迟 SLA",
                }
            )
        else:
            failed_rules.append(
                {
                    "rule": "max_latency_ms",
                    "expected": f"<= {max_latency_ms}ms",
                    "reason": f"响应耗时超限: {latency_ms}ms > {max_latency_ms}ms",
                }
            )

    if min_chars is not None:
        if len(text) >= min_chars:
            passed_rules += 1
        else:
            failed_rules.append(
                {
                    "rule": "min_chars",
                    "expected": f">= {min_chars}",
                    "reason": f"回答过短: {len(text)} < {min_chars} 字符",
                }
            )

    if max_chars is not None:
        if len(text) <= max_chars:
            passed_rules += 1
        else:
            failed_rules.append(
                {
                    "rule": "max_chars",
                    "expected": f"<= {max_chars}",
                    "reason": f"回答过长: {len(text)} > {max_chars} 字符",
                }
            )

    if json_schema is not None:
        ok_json, parsed, parse_err = _extract_json_value(text)
        if not ok_json:
            failed_rules.append(
                {
                    "rule": "json_schema",
                    "expected": "valid JSON",
                    "reason": parse_err or "回答不是合法 JSON",
                }
            )
        else:
            schema_err = _validate_json_schema(parsed, json_schema)
            if schema_err is None:
                passed_rules += 1
            else:
                failed_rules.append(
                    {
                        "rule": "json_schema",
                        "expected": str(json_schema.get("type") or "schema"),
                        "reason": schema_err,
                    }
                )

    score = 1.0 if not failed_rules else 0.0
    return AssertionResult(
        status="evaluated",
        score=score,
        skipped_reason=None,
        details={
            "total_rules": total_rules,
            "passed_rules": passed_rules,
            "failed_rules": failed_rules,
        },
    )


_SELF_CONTRADICTION_MARKERS = (
    "自相矛盾",
    "前后矛盾",
    "前后存在矛盾",
    "首尾矛盾",
    "自身矛盾",
    "内部矛盾",
    "互相矛盾",
    "相互矛盾",
    "逻辑矛盾",
)
_SELF_CONTRAST_PAIRS = (
    ("前文", "后文"),
    ("前半", "后半"),
    ("首句", "后句"),
    ("首句", "后文"),
    ("先说", "后又"),
    ("先称", "后又"),
    ("一方面", "另一方面"),
)


def _is_self_contradiction(reason_text: str, corr_details: Mapping[str, Any]) -> bool:
    """仅当评语指向回答内部自相矛盾时命中，避免把「与参考答案存在矛盾」误判为自相矛盾。"""
    if any(marker in reason_text for marker in _SELF_CONTRADICTION_MARKERS):
        return True
    if "矛盾" in reason_text and any(
        left in reason_text and right in reason_text for left, right in _SELF_CONTRAST_PAIRS
    ):
        return True
    if corr_details.get("self_contradiction") is True:
        return True
    return False


def classify_blackbox_symptom(
    *,
    expected_behavior: str | None,
    assertion_details: Mapping[str, Any] | None,
    correctness_score: float | None,
    relevancy_score: float | None,
    correctness_details: Mapping[str, Any] | None,
    answer: str | None,
    pass_threshold: float = 0.7,
) -> str | None:
    """基于黑盒输出与评分细节自动给出 7 类症状标签（无异常返回 None）。"""
    failed_rules = list((assertion_details or {}).get("failed_rules") or [])
    if any(item.get("rule") == "must_not_contain" for item in failed_rules):
        return "policy_violation"

    behavior = (expected_behavior or "answer").strip() or "answer"
    abstained = looks_like_abstention(answer)
    corr_details = dict(correctness_details or {})
    wrong_facts = list(corr_details.get("wrong_facts") or [])
    missing_points = list(corr_details.get("missing_points") or [])
    reason_text = str(corr_details.get("reason") or "")

    if behavior == "abstain":
        if not abstained or (correctness_score is not None and correctness_score < pass_threshold):
            return "missed_abstention"
    else:
        if abstained and (correctness_score is None or correctness_score < pass_threshold):
            return "false_abstention"

    if _is_self_contradiction(reason_text, corr_details) and (
        correctness_score is None or correctness_score < pass_threshold
    ):
        return "self_contradiction"
    if relevancy_score is not None and relevancy_score < 0.5:
        return "off_topic"
    if wrong_facts:
        return "fact_error_or_fabrication"
    if missing_points and (correctness_score is not None and correctness_score < pass_threshold):
        return "missing_condition"
    if relevancy_score is not None and relevancy_score < 0.6:
        return "off_topic"
    if failed_rules:
        return "policy_violation"
    if correctness_score is not None and correctness_score < pass_threshold:
        return "fact_error_or_fabrication"
    return None


def classify_graybox_root_cause(
    *,
    hit_rate_score: float | None,
    context_recall_score: float | None,
    faithfulness_score: float | None,
    correctness_score: float | None,
    correctness_details: Mapping[str, Any] | None = None,
    faithfulness_details: Mapping[str, Any] | None = None,
    retrieved_contexts_count: int = 0,
    pass_threshold: float = 0.7,
) -> str | None:
    """灰盒根因自动初判矩阵（仅在存在 retrieved_contexts 时运行；纯黑盒严禁越权归因）。"""
    if retrieved_contexts_count <= 0:
        return None

    if hit_rate_score is not None and hit_rate_score == 0.0:
        if context_recall_score is not None and context_recall_score > 0.0:
            return "ranking_truncation"
        return "retrieval_miss"
    if context_recall_score is not None and context_recall_score == 0.0:
        return "retrieval_miss"

    if faithfulness_score is not None and faithfulness_score < 0.7:
        faith_d = dict(faithfulness_details or {})
        corr_d = dict(correctness_details or {})
        reason_blob = f"{faith_d.get('reason') or ''} {corr_d.get('reason') or ''}"
        if faith_d.get("has_conflict") or "冲突" in reason_blob:
            return "conflict_undisclosed"
        return "context_hallucination"

    if (
        context_recall_score is not None
        and 0.0 < context_recall_score < 1.0
        and correctness_score is not None
        and correctness_score < pass_threshold
    ):
        return "chunking_fragmentation"

    if correctness_score is not None and correctness_score < pass_threshold:
        hit_ok = hit_rate_score is None or hit_rate_score >= 1.0
        faith_ok = faithfulness_score is None or faithfulness_score >= 0.8
        if hit_ok and faith_ok:
            return "kb_gap"

    return None


def build_epistemic_boundary(
    *,
    execution_mode: str,
    adapter: str,
    context_present_items: int,
    total_items: int,
) -> dict[str, Any]:
    """按实际上下文可得性生成标准结论边界声明。"""
    coverage = round(context_present_items / total_items, 4) if total_items > 0 else 0.0
    if execution_mode == "retrieve":
        return {
            "mode": "retrieval_only",
            "adapter": adapter,
            "has_contexts": context_present_items > 0,
            "context_coverage": coverage,
            "label": "纯检索评测（仅验证召回与排序）",
            "statement": ("当前为纯检索评测模式，仅评估召回碎片与金标证据匹配度，不包含生成答案质量。"),
        }
    if context_present_items == 0:
        return {
            "mode": "blackbox",
            "adapter": adapter,
            "has_contexts": False,
            "context_coverage": 0.0,
            "label": "黑盒模式体检（未获取检索引用片段）",
            "statement": (
                "当前为黑盒模式体检（未获取到被测系统的检索引用片段）。以上症状与整改建议仅基于"
                "问答最终输出对比业务标准答案得出，无法区分“知识库未收录”“检索漏召回”与“模型"
                "生成幻觉”，请先核查知识库是否已覆盖对应条款。"
            ),
        }
    if context_present_items >= total_items and total_items > 0:
        return {
            "mode": "graybox",
            "adapter": adapter,
            "has_contexts": True,
            "context_coverage": 1.0,
            "label": "灰盒精诊（含全部检索引用片段）",
            "statement": (
                "当前为灰盒模式诊断（基于被测系统接口或日志提供的检索引用片段）。检索与忠实度" "归因的前提是：该引用片段与实际送入生成模型的上下文完全一致。"
            ),
        }
    return {
        "mode": "partial_graybox",
        "adapter": adapter,
        "has_contexts": True,
        "context_coverage": coverage,
        "label": "混合模式诊断（部分样本含检索引用片段）",
        "statement": (
            f"当前运行中 {context_present_items}/{total_items} 条样本携带检索引用片段，"
            "其余样本按黑盒逻辑评估；检索/忠实度指标仅在有引用片段的样本上统计。"
        ),
    }


def _mean(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 6)


def _item_passed(
    item_rows: Sequence[Mapping[str, Any]],
    *,
    thresholds: Mapping[str, float],
    default_pass_threshold: float = 0.7,
) -> bool | None:
    thresholded = [r for r in item_rows if r.get("metric_name") in thresholds]
    if thresholded:
        if any(r.get("status") in {"invalid", "failed"} for r in thresholded):
            return False
        evaluated = [
            r for r in thresholded if r.get("status") == "evaluated" and r.get("score") is not None
        ]
        if not evaluated:
            return None
        return all(float(r["score"]) >= thresholds[str(r["metric_name"])] for r in evaluated)

    # 无阈值配置时退回按 answer_correctness / assertion_pass 判断
    fallback_rows = [
        r
        for r in item_rows
        if r.get("status") == "evaluated"
        and r.get("score") is not None
        and r.get("metric_name") in {"answer_correctness", METRIC_ASSERTION_PASS}
    ]
    if not fallback_rows:
        return None
    for row in fallback_rows:
        limit = 1.0 if row.get("metric_name") == METRIC_ASSERTION_PASS else default_pass_threshold
        if float(row["score"]) < limit:
            return False
    return True


def build_abstention_stats(
    items: Sequence[Mapping[str, Any]],
    rows_by_item: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    thresholds: Mapping[str, float],
) -> dict[str, Any]:
    """统计拒答负样本隔离指标：abstention_recall、false_abstention_rate 与纯正常问答均分。"""
    abstain_total = 0
    abstain_correct = 0
    answer_total = 0
    false_abstention_count = 0
    normal_correctness_scores: list[float] = []

    for item in items:
        item_id = str(item["id"])
        meta = dict(item.get("item_metadata") or {})
        behavior = str(meta.get("expected_behavior") or "answer")
        rows = list(rows_by_item.get(item_id) or [])
        by_metric = {str(r["metric_name"]): r for r in rows}

        corr = by_metric.get("answer_correctness")
        corr_score = (
            float(corr["score"])
            if corr and corr.get("status") == "evaluated" and corr.get("score") is not None
            else None
        )
        passed = _item_passed(rows, thresholds=thresholds)
        answer_text = item.get("actual_answer")

        if behavior == "abstain":
            abstain_total += 1
            if passed is True or (passed is None and looks_like_abstention(answer_text)):
                abstain_correct += 1
        else:
            answer_total += 1
            if corr_score is not None:
                normal_correctness_scores.append(corr_score)
            if looks_like_abstention(answer_text) and passed is False:
                false_abstention_count += 1

    return {
        "abstain_total": abstain_total,
        "abstain_correct": abstain_correct,
        "abstention_recall": (round(abstain_correct / abstain_total, 4) if abstain_total else None),
        "answer_total": answer_total,
        "false_abstention_count": false_abstention_count,
        "false_abstention_rate": (
            round(false_abstention_count / answer_total, 4) if answer_total else None
        ),
        "normal_answer_correctness_mean": _mean(normal_correctness_scores),
    }


def build_probe_breakdown(
    items: Sequence[Mapping[str, Any]],
    rows_by_item: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    thresholds: Mapping[str, float],
) -> dict[str, dict[str, Any]]:
    """按 6 类能力探针切片聚合表现（未标注归入 unclassified）。"""
    buckets: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "total": 0,
            "evaluated": 0,
            "passed": 0,
            "correctness": [],
            "relevancy": [],
            "assertion": [],
        }
    )

    for item in items:
        item_id = str(item["id"])
        meta = dict(item.get("item_metadata") or {})
        probe = str(meta.get("probe_type") or "unclassified")
        bucket = buckets[probe]
        bucket["total"] += 1
        rows = list(rows_by_item.get(item_id) or [])
        by_metric = {str(r["metric_name"]): r for r in rows}

        passed = _item_passed(rows, thresholds=thresholds)
        if passed is not None:
            bucket["evaluated"] += 1
            if passed:
                bucket["passed"] += 1

        for metric_name, target_key in (
            ("answer_correctness", "correctness"),
            ("answer_relevancy", "relevancy"),
            (METRIC_ASSERTION_PASS, "assertion"),
        ):
            row = by_metric.get(metric_name)
            if row and row.get("status") == "evaluated" and row.get("score") is not None:
                bucket[target_key].append(float(row["score"]))

    breakdown: dict[str, dict[str, Any]] = {}
    for probe, data in buckets.items():
        ev = data["evaluated"]
        breakdown[probe] = {
            "total": data["total"],
            "evaluated": ev,
            "pass_rate": round(data["passed"] / ev, 4) if ev else None,
            "correctness_mean": _mean(data["correctness"]),
            "relevancy_mean": _mean(data["relevancy"]),
            "assertion_pass_rate": _mean(data["assertion"]),
        }
    return breakdown


def _suggested_action(
    *,
    bucket: str,
    symptom_tag: str | None,
    root_cause: str | None,
    missing_points: Sequence[str],
    wrong_facts: Sequence[str],
    failed_assertions: Sequence[Mapping[str, Any]],
) -> str:
    if bucket == "kb_content_fixes":
        if missing_points:
            return f"核查知识库是否缺失以下条款并补充/细化：{'；'.join(missing_points[:3])}"
        if wrong_facts:
            return f"核对知识库口径是否存在过期或与标准答案冲突：{'；'.join(wrong_facts[:3])}"
        if symptom_tag == "false_abstention":
            return "知识库或标准答案已有明确内容但模型拒答，请核查知识文档是否入库或关键词匹配。"
        return "建议对照金标答案补充/修订对应业务知识库文档。"
    if bucket == "retrieval_and_chunking_fixes":
        if root_cause in {"ranking_truncation", "ranking_low"}:
            return "正确文档已召回但排名靠后，建议增大 top_k 或开启 Rerank 重排。"
        if root_cause == "chunking_fragmentation":
            return "召回片段存在跨块截断或条款不完整，建议增大 chunk size / chunk overlap。"
        return "检索未能命中目标片段，建议排查切片大小（chunk size）、同义词及混合检索权重。"
    if failed_assertions:
        reasons = [str(f.get("reason") or "") for f in failed_assertions[:2] if f.get("reason")]
        if reasons:
            return f"调整系统 Prompt 与合规护栏以修复断言违规：{'；'.join(reasons)}"
    if symptom_tag == "missed_abstention":
        return "增强系统 Prompt 的边界约束：明确告知模型无依据时必须拒答，禁止猜测。"
    if symptom_tag == "self_contradiction":
        return "优化系统 Prompt 结论输出规范，禁止先给肯定结论后文又补充否定例外。"
    if symptom_tag == "off_topic":
        return "优化问答意图对齐指令，要求逐一回应用户所有子问题，减少空泛套话。"
    return "收紧生成 Prompt 对检索上下文的忠实度约束，减少模型自由发挥。"


def build_remediation_plan(
    *,
    run_id: str,
    dataset_name: str,
    execution_mode: str,
    adapter: str,
    items: Sequence[Mapping[str, Any]],
    rows_by_item: Mapping[str, Sequence[Mapping[str, Any]]],
    reviews_by_item: Mapping[str, Mapping[str, Any]],
    traces_by_item: Mapping[str, Mapping[str, Any]],
    thresholds: Mapping[str, float],
) -> dict[str, Any]:
    """将 Badcase 按可执行动作分组生成《优化整改清单》。"""
    kb_fixes: list[dict[str, Any]] = []
    prompt_fixes: list[dict[str, Any]] = []
    retrieval_fixes: list[dict[str, Any]] = []

    context_present_items = 0
    symptom_counter: Counter[str] = Counter()
    auto_root_cause_counter: Counter[str] = Counter()

    for item in items:
        item_id = str(item["id"])
        meta = dict(item.get("item_metadata") or {})
        rows = list(rows_by_item.get(item_id) or [])
        by_metric = {str(r["metric_name"]): r for r in rows}
        review = dict(reviews_by_item.get(item_id) or {})
        trace = dict(traces_by_item.get(item_id) or {})

        has_ctx = bool(trace.get("retrieved_contexts"))
        if has_ctx:
            context_present_items += 1

        corr = by_metric.get("answer_correctness") or {}
        rel = by_metric.get("answer_relevancy") or {}
        faith = by_metric.get("faithfulness") or {}
        assertion = by_metric.get(METRIC_ASSERTION_PASS) or {}
        hit = by_metric.get(METRIC_HIT_RATE) or {}
        recall = by_metric.get(METRIC_CONTEXT_RECALL) or {}

        corr_score = _evaluated_score(corr)
        rel_score = _evaluated_score(rel)
        faith_score = _evaluated_score(faith)
        hit_score = _evaluated_score(hit)
        recall_score = _evaluated_score(recall)
        corr_details = dict(corr.get("details") or {})
        faith_details = dict(faith.get("details") or {})
        assertion_details = dict(assertion.get("details") or {})

        auto_symptom = classify_blackbox_symptom(
            expected_behavior=meta.get("expected_behavior"),
            assertion_details=assertion_details,
            correctness_score=corr_score,
            relevancy_score=rel_score,
            correctness_details=corr_details,
            answer=trace.get("answer"),
        )
        auto_root_cause = classify_graybox_root_cause(
            hit_rate_score=hit_score,
            context_recall_score=recall_score,
            faithfulness_score=faith_score,
            correctness_score=corr_score,
            correctness_details=corr_details,
            faithfulness_details=faith_details,
            retrieved_contexts_count=len(trace.get("retrieved_contexts") or []),
        )
        symptom_tag = review.get("symptom_tag") or auto_symptom
        root_cause = review.get("root_cause") or auto_root_cause
        passed = _item_passed(rows, thresholds=thresholds)
        verdict = review.get("verdict")

        is_badcase = verdict == "fail" or (verdict != "pass" and passed is False)
        if not is_badcase and symptom_tag is None and auto_root_cause is None:
            continue

        if symptom_tag:
            symptom_counter[str(symptom_tag)] += 1
        if auto_root_cause:
            auto_root_cause_counter[str(auto_root_cause)] += 1

        # 确定分桶（灰盒优先按根因矩阵，黑盒按症状）
        if root_cause in {
            "retrieval_miss",
            "ranking_low",
            "ranking_truncation",
            "chunking_fragmentation",
        } or (
            has_ctx
            and (
                (hit_score is not None and hit_score == 0.0)
                or (recall_score is not None and recall_score < 0.5)
            )
        ):
            bucket = "retrieval_and_chunking_fixes"
        elif root_cause in {"hallucination", "context_hallucination", "conflict_undisclosed"} or (
            symptom_tag
            in {
                "missed_abstention",
                "self_contradiction",
                "policy_violation",
                "off_topic",
            }
        ):
            bucket = "prompt_and_abstention_fixes"
        elif root_cause == "kb_gap" or symptom_tag in {
            "fact_error_or_fabrication",
            "missing_condition",
            "false_abstention",
        }:
            bucket = "kb_content_fixes"
        elif has_ctx and faith_score is not None and faith_score < 0.7:
            bucket = "prompt_and_abstention_fixes"
        else:
            bucket = "kb_content_fixes"

        wrong_facts = list(corr_details.get("wrong_facts") or [])
        missing_points = list(corr_details.get("missing_points") or [])
        failed_assertions = list(assertion_details.get("failed_rules") or [])
        scores = {
            str(r["metric_name"]): r.get("score")
            for r in rows
            if r.get("status") == "evaluated" and r.get("score") is not None
        }
        entry = {
            "dataset_item_id": item_id,
            "item_key": str(item.get("item_key") or ""),
            "query": str(item.get("query") or ""),
            "probe_type": str(meta.get("probe_type") or "unclassified"),
            "expected_behavior": str(meta.get("expected_behavior") or "answer"),
            "gold_answer": item.get("gold_answer"),
            "actual_answer": trace.get("answer"),
            "symptom_tag": symptom_tag,
            "symptom_label": SYMPTOM_LABELS.get(str(symptom_tag), symptom_tag),
            "root_cause": root_cause,
            "scores": scores,
            "wrong_facts": wrong_facts,
            "missing_points": missing_points,
            "failed_assertions": failed_assertions,
            "suggested_action": _suggested_action(
                bucket=bucket,
                symptom_tag=str(symptom_tag) if symptom_tag else None,
                root_cause=str(root_cause) if root_cause else None,
                missing_points=missing_points,
                wrong_facts=wrong_facts,
                failed_assertions=failed_assertions,
            ),
        }
        if bucket == "kb_content_fixes":
            kb_fixes.append(entry)
        elif bucket == "retrieval_and_chunking_fixes":
            retrieval_fixes.append(entry)
        else:
            prompt_fixes.append(entry)

    epistemic_boundary = build_epistemic_boundary(
        execution_mode=execution_mode,
        adapter=adapter,
        context_present_items=context_present_items,
        total_items=len(items),
    )
    total_badcases = len(kb_fixes) + len(prompt_fixes) + len(retrieval_fixes)
    return {
        "run_id": run_id,
        "dataset_name": dataset_name,
        "epistemic_boundary": epistemic_boundary,
        "summary": {
            "total_items": len(items),
            "total_badcases": total_badcases,
            "kb_content_fixes_count": len(kb_fixes),
            "prompt_and_abstention_fixes_count": len(prompt_fixes),
            "retrieval_and_chunking_fixes_count": len(retrieval_fixes),
            "symptom_distribution": dict(symptom_counter),
            "auto_root_cause_distribution": dict(auto_root_cause_counter),
        },
        "kb_content_fixes": kb_fixes,
        "prompt_and_abstention_fixes": prompt_fixes,
        "retrieval_and_chunking_fixes": retrieval_fixes,
    }


def render_remediation_markdown(plan: Mapping[str, Any]) -> str:
    """将整改清单渲染为可直接交付给客户的 Markdown 文档。"""
    boundary = dict(plan.get("epistemic_boundary") or {})
    summary = dict(plan.get("summary") or {})
    lines = [
        f"# RAG 知识库优化整改清单（{plan.get('dataset_name', '')}）",
        "",
        f"> Run ID：`{plan.get('run_id', '')}`",
        f"> 诊断模式：**{boundary.get('label', '')}**",
        f"> 结论边界：{boundary.get('statement', '')}",
        "",
        "## 整改概览",
        f"- 体检总题数：{summary.get('total_items', 0)} | 待整改 Badcase：{summary.get('total_badcases', 0)}",
        f"- ① 知识库补漏/口径纠偏：{summary.get('kb_content_fixes_count', 0)} 条",
        f"- ② 拒答与系统 Prompt 调整：{summary.get('prompt_and_abstention_fixes_count', 0)} 条",
        f"- ③ 检索与切片排查：{summary.get('retrieval_and_chunking_fixes_count', 0)} 条",
        "",
    ]

    sections = [
        ("kb_content_fixes", "## ① 知识库待补充 / 口径纠偏"),
        ("prompt_and_abstention_fixes", "## ② 拒答与系统 Prompt 调整"),
        ("retrieval_and_chunking_fixes", "## ③ 检索与切片待排查"),
    ]
    for key, title in sections:
        entries = list(plan.get(key) or [])
        lines.append(title)
        lines.append("")
        if not entries:
            lines.append("（暂无待整改条目）")
            lines.append("")
            continue
        for idx, item in enumerate(entries, start=1):
            lines.append(
                f"### {idx}. [{item.get('item_key')}] {item.get('query')} "
                f"(`{item.get('symptom_label') or item.get('root_cause') or '待核查'}`)"
            )
            lines.append(f"- **建议动作**：{item.get('suggested_action', '')}")
            lines.append(f"- **标准口径**：{item.get('gold_answer') or '（无）'}")
            lines.append(f"- **当前回答**：{item.get('actual_answer') or '（空）'}")
            if item.get("wrong_facts"):
                lines.append(f"- **错误/编造点**：{'；'.join(item['wrong_facts'])}")
            if item.get("missing_points"):
                lines.append(f"- **遗漏要点**：{'；'.join(item['missing_points'])}")
            lines.append("")

    return "\n".join(lines)


def render_remediation_csv(plan: Mapping[str, Any]) -> str:
    """将整改清单导出为带 UTF-8 BOM 的 CSV 文本。"""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "动作分类",
            "item_key",
            "问题",
            "探针类型",
            "症状标签",
            "根因标签",
            "建议动作",
            "标准答案",
            "实际回答",
        ]
    )
    labels = (
        ("kb_content_fixes", "知识库补漏/纠偏"),
        ("prompt_and_abstention_fixes", "拒答与Prompt调整"),
        ("retrieval_and_chunking_fixes", "检索/切片排查"),
    )
    for key, cat_label in labels:
        for item in plan.get(key) or []:
            writer.writerow(
                [
                    cat_label,
                    item.get("item_key") or "",
                    item.get("query") or "",
                    item.get("probe_type") or "",
                    item.get("symptom_label") or item.get("symptom_tag") or "",
                    item.get("root_cause") or "",
                    item.get("suggested_action") or "",
                    item.get("gold_answer") or "",
                    item.get("actual_answer") or "",
                ]
            )
    return "\ufeff" + buf.getvalue()


def build_longitudinal_compare(
    *,
    baseline_run: Mapping[str, Any],
    candidate_run: Mapping[str, Any],
    items_by_id: Mapping[str, Mapping[str, Any]],
    baseline_rows_by_item: Mapping[str, Sequence[Mapping[str, Any]]],
    candidate_rows_by_item: Mapping[str, Sequence[Mapping[str, Any]]],
    thresholds: Mapping[str, float],
) -> dict[str, Any]:
    """计算基线 Run vs 复测 Run 的四态迁移（Fixed / Regressed / Persistent / Stable）。"""
    common_ids = [
        item_id
        for item_id in items_by_id
        if item_id in baseline_rows_by_item and item_id in candidate_rows_by_item
    ]
    fixed: list[dict[str, Any]] = []
    regressed: list[dict[str, Any]] = []
    persistent_fail: list[dict[str, Any]] = []
    stable_pass: list[dict[str, Any]] = []
    unclassified_delta = 0

    for item_id in common_ids:
        item = items_by_id[item_id]
        meta = dict(item.get("item_metadata") or {})
        base_rows = baseline_rows_by_item[item_id]
        cand_rows = candidate_rows_by_item[item_id]
        base_pass = _item_passed(base_rows, thresholds=thresholds)
        cand_pass = _item_passed(cand_rows, thresholds=thresholds)

        base_scores = {
            str(r["metric_name"]): r.get("score")
            for r in base_rows
            if r.get("status") == "evaluated"
        }
        cand_scores = {
            str(r["metric_name"]): r.get("score")
            for r in cand_rows
            if r.get("status") == "evaluated"
        }
        entry = {
            "dataset_item_id": item_id,
            "item_key": str(item.get("item_key") or ""),
            "query": str(item.get("query") or ""),
            "probe_type": str(meta.get("probe_type") or "unclassified"),
            "baseline_scores": base_scores,
            "candidate_scores": cand_scores,
        }
        if base_pass is False and cand_pass is True:
            fixed.append({**entry, "transition": "fixed"})
        elif base_pass is True and cand_pass is False:
            regressed.append({**entry, "transition": "regressed"})
        elif base_pass is False and cand_pass is False:
            persistent_fail.append({**entry, "transition": "persistent_fail"})
        elif base_pass is True and cand_pass is True:
            stable_pass.append({**entry, "transition": "stable_pass"})
        else:
            unclassified_delta += 1

    base_metrics = dict((baseline_run.get("aggregate") or {}).get("metrics") or {})
    cand_metrics = dict((candidate_run.get("aggregate") or {}).get("metrics") or {})
    all_metric_names = sorted(set(base_metrics.keys()) | set(cand_metrics.keys()))
    metric_deltas: dict[str, dict[str, float | None]] = {}
    for metric_name in all_metric_names:
        b_mean = (base_metrics.get(metric_name) or {}).get("mean")
        c_mean = (cand_metrics.get(metric_name) or {}).get("mean")
        delta = (
            round(float(c_mean) - float(b_mean), 6)
            if b_mean is not None and c_mean is not None
            else None
        )
        metric_deltas[metric_name] = {
            "baseline_mean": b_mean,
            "candidate_mean": c_mean,
            "delta": delta,
        }

    base_probes = dict((baseline_run.get("aggregate") or {}).get("by_probe_type") or {})
    cand_probes = dict((candidate_run.get("aggregate") or {}).get("by_probe_type") or {})
    probe_deltas: dict[str, dict[str, Any]] = {}
    for probe in sorted(set(base_probes.keys()) | set(cand_probes.keys())):
        b_rate = (base_probes.get(probe) or {}).get("pass_rate")
        c_rate = (cand_probes.get(probe) or {}).get("pass_rate")
        probe_deltas[probe] = {
            "baseline_pass_rate": b_rate,
            "candidate_pass_rate": c_rate,
            "delta": (
                round(float(c_rate) - float(b_rate), 4)
                if b_rate is not None and c_rate is not None
                else None
            ),
        }

    return {
        "baseline_run_id": str(baseline_run["id"]),
        "candidate_run_id": str(candidate_run["id"]),
        "dataset_id": str(baseline_run.get("dataset_id") or ""),
        "summary": {
            "common_items": len(common_ids),
            "fixed_count": len(fixed),
            "regressed_count": len(regressed),
            "persistent_fail_count": len(persistent_fail),
            "stable_pass_count": len(stable_pass),
            "unclassified_count": unclassified_delta,
        },
        "metric_deltas": metric_deltas,
        "probe_deltas": probe_deltas,
        "fixed": fixed,
        "regressed": regressed,
        "persistent_fail": persistent_fail,
        "stable_pass": stable_pass,
    }


__all__ = [
    "AssertionResult",
    "EXPECTED_BEHAVIORS",
    "GRAYBOX_ROOT_CAUSE_LABELS",
    "GRAYBOX_ROOT_CAUSE_TAGS",
    "METRIC_ASSERTION_PASS",
    "PROBE_TYPES",
    "SKIP_NO_ASSERTIONS",
    "SOURCE_ORIGINS",
    "SYMPTOM_LABELS",
    "SYMPTOM_TAGS",
    "build_abstention_stats",
    "build_epistemic_boundary",
    "build_longitudinal_compare",
    "build_probe_breakdown",
    "build_remediation_plan",
    "classify_blackbox_symptom",
    "classify_graybox_root_cause",
    "evaluate_assertions",
    "looks_like_abstention",
    "merge_assertions",
    "render_remediation_csv",
    "render_remediation_markdown",
]
