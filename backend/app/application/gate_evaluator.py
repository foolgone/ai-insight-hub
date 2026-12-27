"""RAG CI/CD 回归门禁纯函数判定器与 PR 评论 Markdown 渲染（Phase 6 PR-4）。

分层约束：
- 位于 ``app/application`` 层，仅依赖 Python 标准库，无 DB / FastAPI / services 依赖；
- 支持 4 条门禁规则：
  1. 绝对底线（``absolute_floors``）
  2. 相对基线回归容差带（``max_relative_drop``）
  3. 逐题退化样本上限（``max_regressed_cases``）
  4. 评测健康度（``max_invalid_rate`` + ``fail_on_partial``）
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

_EPS = 1e-9
_NON_TERMINAL_STATUSES = frozenset({"pending", "running"})


def _fmt_score(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.3f}"


def _fmt_delta(value: float | None) -> str:
    if value is None:
        return "—"
    sign = "+" if value > 0 else ""
    return f"{sign}{value:.3f}"


def _extract_regressed_cases(
    *,
    run_id: str,
    compare_data: Mapping[str, Any] | None,
    base_ui_url: str | None = None,
) -> list[dict[str, Any]]:
    """从纵向对比结果提取结构化退化样本列表（附直达 CaseDetail 链接）。"""
    if not compare_data:
        return []
    prefix = (base_ui_url or "").rstrip("/")
    out: list[dict[str, Any]] = []
    for entry in compare_data.get("regressed") or []:
        item_id = str(entry.get("dataset_item_id") or "")
        base_scores = dict(entry.get("baseline_scores") or {})
        cand_scores = dict(entry.get("candidate_scores") or {})

        worst_metric: str | None = None
        worst_drop = -1.0
        worst_base: float | None = None
        worst_cand: float | None = None
        for metric_name, cand_val in cand_scores.items():
            if cand_val is None:
                continue
            base_val = base_scores.get(metric_name)
            drop = (
                (float(base_val) - float(cand_val))
                if base_val is not None
                else 1.0 - float(cand_val)
            )
            if drop > worst_drop:
                worst_drop = drop
                worst_metric = str(metric_name)
                worst_base = float(base_val) if base_val is not None else None
                worst_cand = float(cand_val)

        rel_url = (
            f"/rag-evaluations/{run_id}/cases/{item_id}"
            if item_id
            else f"/rag-evaluations/{run_id}"
        )
        detail_url = f"{prefix}{rel_url}" if prefix else rel_url
        out.append(
            {
                "dataset_item_id": item_id,
                "item_key": str(entry.get("item_key") or ""),
                "query": str(entry.get("query") or ""),
                "metric": worst_metric,
                "baseline_score": round(worst_base, 6) if worst_base is not None else None,
                "candidate_score": round(worst_cand, 6) if worst_cand is not None else None,
                "detail_url": detail_url,
            }
        )
    out.sort(
        key=lambda row: (
            (row["baseline_score"] - row["candidate_score"])
            if row["baseline_score"] is not None and row["candidate_score"] is not None
            else 0.0
        ),
        reverse=True,
    )
    return out


def render_gate_markdown(report: Mapping[str, Any]) -> str:
    """渲染可直接贴入 GitHub PR 评论的 Markdown 门禁报告。"""
    verdict = str(report.get("verdict") or "fail")
    if verdict == "pass":
        headline = "### ✅ AI Insight Hub RAG 回归门禁通过"
    elif verdict == "pending":
        headline = "### ⏳ AI Insight Hub RAG 回归门禁执行中"
    else:
        headline = "### ❌ AI Insight Hub RAG 回归门禁未通过"

    cache = dict(report.get("cache_stats") or {})
    hits = int(cache.get("hits") or 0)
    misses = int(cache.get("misses") or 0)
    cache_line = (
        f"命中 {hits}/{hits + misses}"
        if (hits + misses) > 0
        else ("已关闭" if cache.get("enabled") is False else "无 Judge 调用（0 LLM 成本）")
    )

    lines = [
        headline,
        "",
        f"- **数据集**：`{report.get('dataset_name') or '—'}`",
        f"- **Run ID**：`{report.get('run_id')}`（状态：`{report.get('status')}`）",
        f"- **基线 Run**：`{report.get('baseline_run_id') or '无基线（仅校验绝对底线）'}`",
        f"- **Judge 缓存**：{cache_line}",
        "",
    ]

    reasons = list(report.get("reasons") or [])
    if reasons:
        lines.append("#### 阻断原因")
        for reason in reasons:
            lines.append(f"- {reason}")
        lines.append("")

    metrics = list(report.get("metrics") or [])
    if metrics:
        lines.extend(
            [
                "#### 指标对比",
                "",
                "| 指标 | 基线 | 本次 | 变化 | 绝对底线 | 最大容差 | 结论 |",
                "| --- | ---: | ---: | ---: | ---: | ---: | :---: |",
            ]
        )
        for row in metrics:
            icon = "✅" if row.get("passed") else "❌"
            lines.append(
                f"| `{row.get('metric')}` | {_fmt_score(row.get('baseline'))} | "
                f"{_fmt_score(row.get('candidate'))} | {_fmt_delta(row.get('delta'))} | "
                f"{_fmt_score(row.get('floor'))} | {_fmt_score(row.get('max_drop'))} | {icon} |"
            )
        lines.append("")

    regressed_cases = list(report.get("regressed_cases") or [])
    if regressed_cases:
        lines.extend(
            [
                f"#### 退化样本（共 {len(regressed_cases)} 条，展示前 {min(10, len(regressed_cases))} 条）",
                "",
                "| 题号 | 问题 | 指标 | 基线 → 本次 | 详情 |",
                "| --- | --- | --- | ---: | --- |",
            ]
        )
        for item in regressed_cases[:10]:
            query_preview = str(item.get("query") or "").replace("|", "\\|").replace("\n", " ")[:60]
            score_pair = (
                f"{_fmt_score(item.get('baseline_score'))} → "
                f"{_fmt_score(item.get('candidate_score'))}"
            )
            detail_url = str(item.get("detail_url") or "")
            link = f"[查看诊断]({detail_url})" if detail_url else "—"
            lines.append(
                f"| `{item.get('item_key') or '—'}` | {query_preview} | "
                f"`{item.get('metric') or '—'}` | {score_pair} | {link} |"
            )
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def evaluate_gate(
    *,
    run_id: str,
    dataset_name: str,
    run_status: str,
    run_aggregate: Mapping[str, Any] | None,
    total_items: int,
    invalid_items: int,
    failed_items: int,
    gate_policy: Mapping[str, Any] | None,
    baseline_run_id: str | None = None,
    baseline_aggregate: Mapping[str, Any] | None = None,
    compare_data: Mapping[str, Any] | None = None,
    base_ui_url: str | None = None,
) -> dict[str, Any]:
    """执行 4 条回归门禁规则并返回完整结构化报告与 PR Markdown。"""
    policy = dict(gate_policy or {})
    absolute_floors = {str(k): float(v) for k, v in (policy.get("absolute_floors") or {}).items()}
    max_relative_drop = {
        str(k): float(v) for k, v in (policy.get("max_relative_drop") or {}).items()
    }
    max_regressed_cases = policy.get("max_regressed_cases")
    if max_regressed_cases is not None:
        max_regressed_cases = int(max_regressed_cases)
    max_invalid_rate = policy.get("max_invalid_rate")
    if max_invalid_rate is not None:
        max_invalid_rate = float(max_invalid_rate)
    fail_on_partial = bool(policy.get("fail_on_partial", True))

    cache_raw = dict((run_aggregate or {}).get("judge_cache") or {})
    cache_stats = {
        "enabled": bool(cache_raw.get("enabled", True)),
        "hits": int(cache_raw.get("hits") or 0),
        "misses": int(cache_raw.get("misses") or 0),
        "hit_rate": cache_raw.get("hit_rate"),
    }

    if run_status in _NON_TERMINAL_STATUSES:
        pending_report: dict[str, Any] = {
            "run_id": run_id,
            "baseline_run_id": baseline_run_id,
            "dataset_name": dataset_name,
            "status": run_status,
            "verdict": "pending",
            "exit_code": 2,
            "reasons": ["评测任务仍在执行中，尚未进入终态"],
            "metrics": [],
            "regressed_cases": [],
            "cache_stats": cache_stats,
        }
        pending_report["markdown_summary"] = render_gate_markdown(pending_report)
        return pending_report

    reasons: list[str] = []

    # 规则 4：评测健康度
    if run_status in ("failed", "cancelled"):
        reasons.append(f"评测运行未成功完成（status={run_status}）")
    elif run_status == "partial_failed" and fail_on_partial:
        reasons.append(
            f"评测存在部分失败样本（status=partial_failed, failed_items={failed_items}），且 fail_on_partial=true"
        )

    if total_items > 0 and max_invalid_rate is not None:
        invalid_rate = round(invalid_items / total_items, 4)
        if invalid_rate > max_invalid_rate + _EPS:
            reasons.append(
                f"无效样本率过高（{invalid_rate:.1%} > {max_invalid_rate:.1%}，"
                f"invalid_items={invalid_items}/{total_items}）"
            )

    # 规则 1（绝对底线）& 规则 2（相对基线容差带）
    cand_metrics = dict((run_aggregate or {}).get("metrics") or {})
    base_metrics = dict((baseline_aggregate or {}).get("metrics") or {})
    metric_names = sorted(
        set(absolute_floors.keys()) | set(max_relative_drop.keys()) | set(cand_metrics.keys())
    )

    metric_rows: list[dict[str, Any]] = []
    for metric_name in metric_names:
        cand_raw = (cand_metrics.get(metric_name) or {}).get("mean")
        base_raw = (base_metrics.get(metric_name) or {}).get("mean")
        cand_val = round(float(cand_raw), 6) if cand_raw is not None else None
        base_val = round(float(base_raw), 6) if base_raw is not None else None
        delta = (
            round(cand_val - base_val, 6) if cand_val is not None and base_val is not None else None
        )
        floor = absolute_floors.get(metric_name)
        max_drop = max_relative_drop.get(metric_name)
        passed = True

        if floor is not None:
            if cand_val is None:
                passed = False
                reasons.append(f"{metric_name} 缺少有效均值，无法满足绝对底线 {floor:.3f}")
            elif cand_val + _EPS < floor:
                passed = False
                reasons.append(f"{metric_name} 低于绝对底线（{cand_val:.3f} < {floor:.3f}）")

        if max_drop is not None and base_val is not None:
            if cand_val is None:
                passed = False
                reasons.append(f"{metric_name} 缺少本次均值，无法与基线 {base_val:.3f} 对比")
            else:
                drop = base_val - cand_val
                if drop > max_drop + _EPS:
                    passed = False
                    reasons.append(
                        f"{metric_name} 较基线下降 {drop:.3f}（{base_val:.3f} → {cand_val:.3f}），"
                        f"超过容差 {max_drop:.3f}"
                    )

        metric_rows.append(
            {
                "metric": metric_name,
                "baseline": base_val,
                "candidate": cand_val,
                "delta": delta,
                "floor": floor,
                "max_drop": max_drop,
                "passed": passed,
            }
        )

    # 规则 3：退化样本数上限
    regressed_cases = _extract_regressed_cases(
        run_id=run_id,
        compare_data=compare_data,
        base_ui_url=base_ui_url,
    )
    if max_regressed_cases is not None and len(regressed_cases) > max_regressed_cases:
        reasons.append(f"逐题退化样本数超限（{len(regressed_cases)} > {max_regressed_cases}）")

    verdict = "pass" if not reasons else "fail"
    report: dict[str, Any] = {
        "run_id": run_id,
        "baseline_run_id": baseline_run_id,
        "dataset_name": dataset_name,
        "status": run_status,
        "verdict": verdict,
        "exit_code": 0 if verdict == "pass" else 1,
        "reasons": reasons,
        "metrics": metric_rows,
        "regressed_cases": regressed_cases,
        "cache_stats": cache_stats,
    }
    report["markdown_summary"] = render_gate_markdown(report)
    return report


__all__ = ["evaluate_gate", "render_gate_markdown"]
