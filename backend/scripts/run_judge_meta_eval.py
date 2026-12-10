"""Phase 4 阶段 0：Judge 自检（Meta-Evaluation）CLI 实验脚本。

基于人工金标锚点集（``tests/fixtures/rag_judge_golden_anchors_v1.json``），
使用内存态 ``RagTrace`` + ``QaDatasetItem`` 直接调用 ``judge_trace(None, ...)``，
并行跑出指定 Prompt 版本（默认 ``v1.0.0`` 与 ``v1.2.5``）的人机一致性、扰动敏感度与跨次稳定性。

示例：
    python scripts/run_judge_meta_eval.py --versions v1.0.0 v1.2.5 ^
        --output-json tests/prompt/golden_outputs/judge_meta_eval_v1.json ^
        --output-md ../docs/04-development/27-Phase4-阶段0-Judge自检与定标报告.md
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.rag_judge_agent import RagJudgeAgent  # noqa: E402
from app.application.judge_meta_eval import (  # noqa: E402
    AnchorCase,
    CaseMetricResult,
    check_meta_eval_gates,
    evaluate_calibration,
    evaluate_perturbations,
    evaluate_stability,
    load_anchor_cases,
    render_markdown_report,
)
from app.core.config import settings  # noqa: E402
from app.core.llm import LLMClient  # noqa: E402
from app.models import QaDatasetItem, RagTrace  # noqa: E402
from app.schemas.agents.rag_judge import RagJudgeMetric  # noqa: E402
from app.services.rag_judge_service import JudgeOutcome, judge_trace  # noqa: E402

DEFAULT_ANCHORS = BACKEND_DIR / "tests" / "fixtures" / "rag_judge_golden_anchors_v1.json"


def _build_trace_and_item(case: AnchorCase) -> tuple[RagTrace, QaDatasetItem]:
    user_id = uuid.uuid4()
    trace = RagTrace(
        id=uuid.uuid4(),
        user_id=user_id,
        adapter="meta_eval",
        mode="query",
        context_source="agent_chat",
        query=case.query,
        answer=case.answer,
        status="success",
        retrieved_contexts=[{"content": ctx} for ctx in case.contexts],
    )
    item = QaDatasetItem(
        id=uuid.uuid4(),
        version_id=uuid.uuid4(),
        item_key=case.case_id,
        query=case.query,
        gold_answer=case.gold_answer,
    )
    return trace, item


def _to_case_metric_result(outcome: JudgeOutcome) -> CaseMetricResult:
    return CaseMetricResult(
        metric_name=outcome.metric_name,
        status=outcome.status,
        score=outcome.score,
        details=dict(outcome.details or {}),
        latency_ms=outcome.latency_ms,
        error_message=outcome.error_message,
        invalid_reason=outcome.invalid_reason,
        skipped_reason=outcome.skipped_reason,
    )


def _accumulate_usage(outcomes: list[JudgeOutcome], usage_totals: dict[str, Any]) -> None:
    for out in outcomes:
        tu = (out.details or {}).get("token_usage") or {}
        usage_totals["input_tokens"] += int(tu.get("input") or 0)
        usage_totals["output_tokens"] += int(tu.get("output") or 0)


def _make_agent_factory(
    *,
    prompt_version: str,
    model: str | None,
) -> Any:
    llm_override = LLMClient(model=model) if model else None

    def _factory(metric: RagJudgeMetric) -> RagJudgeAgent:
        return RagJudgeAgent(
            metric,
            llm=llm_override,
            prompt_version=prompt_version,
        )

    return _factory


async def _run_batch(
    cases: list[AnchorCase],
    *,
    prompt_version: str,
    metrics: list[RagJudgeMetric],
    model: str | None,
    concurrency: int,
    usage_totals: dict[str, Any],
) -> dict[str, dict[str, CaseMetricResult]]:
    sem = asyncio.Semaphore(max(1, concurrency))
    factory = _make_agent_factory(prompt_version=prompt_version, model=model)

    async def _eval_one(case: AnchorCase) -> tuple[str, dict[str, CaseMetricResult]]:
        trace, item = _build_trace_and_item(case)
        async with sem:
            outcomes = await judge_trace(
                None,
                trace=trace,
                item=item,
                metrics=metrics,
                agent_factory=factory,
                prompt_version=prompt_version,
            )
        _accumulate_usage(outcomes, usage_totals)
        return case.case_id, {out.metric_name: _to_case_metric_result(out) for out in outcomes}

    pairs = await asyncio.gather(*(_eval_one(case) for case in cases))
    return dict(pairs)


def _serialize_results(
    results_by_case: dict[str, dict[str, CaseMetricResult]],
) -> dict[str, dict[str, Any]]:
    serialized: dict[str, dict[str, Any]] = {}
    for cid, metric_map in results_by_case.items():
        serialized[cid] = {}
        for metric_name, res in metric_map.items():
            serialized[cid][metric_name] = {
                "status": res.status,
                "score": res.score,
                "latency_ms": res.latency_ms,
                "invalid_reason": res.invalid_reason,
                "skipped_reason": res.skipped_reason,
                "error_message": res.error_message,
                "reason": res.details.get("reason"),
                "missing_points": res.details.get("missing_points"),
                "wrong_facts": res.details.get("wrong_facts"),
            }
    return serialized


async def _run_version(
    *,
    prompt_version: str,
    cases: list[AnchorCase],
    metrics: list[RagJudgeMetric],
    stability_repeats: int,
    concurrency: int,
    model: str | None,
    pass_threshold: float,
) -> dict[str, Any]:
    started = time.perf_counter()
    usage_totals: dict[str, Any] = {"input_tokens": 0, "output_tokens": 0}

    print(f"[{prompt_version}] 开始全量校准与扰动评测（{len(cases)} 题）...")
    primary_results = await _run_batch(
        cases,
        prompt_version=prompt_version,
        metrics=metrics,
        model=model,
        concurrency=concurrency,
        usage_totals=usage_totals,
    )

    stability_cases = [case for case in cases if case.stability_subset]
    if not stability_cases:
        stability_cases = cases[: min(10, len(cases))]

    repeat_runs: list[dict[str, dict[str, CaseMetricResult]]] = [
        {case.case_id: primary_results[case.case_id] for case in stability_cases}
    ]
    for round_idx in range(2, stability_repeats + 1):
        print(
            f"[{prompt_version}] 稳定性重复轮次 {round_idx}/{stability_repeats}"
            f"（{len(stability_cases)} 题）..."
        )
        round_res = await _run_batch(
            stability_cases,
            prompt_version=prompt_version,
            metrics=metrics,
            model=model,
            concurrency=concurrency,
            usage_totals=usage_totals,
        )
        repeat_runs.append(round_res)

    elapsed = round(time.perf_counter() - started, 2)
    usage_totals["elapsed_seconds"] = elapsed

    calibration = evaluate_calibration(cases, primary_results, pass_threshold=pass_threshold)
    perturbations = evaluate_perturbations(cases, primary_results)
    stability = (
        evaluate_stability(repeat_runs, pass_threshold=pass_threshold)
        if len(repeat_runs) >= 2
        else {"repeats": 1, "case_count": len(stability_cases), "metrics": {}}
    )
    gates = check_meta_eval_gates(calibration, perturbations, stability)
    print(
        f"[{prompt_version}] 完成：耗时 {elapsed}s, overall_passed={gates['overall_passed']}, "
        f"in={usage_totals['input_tokens']}, out={usage_totals['output_tokens']}"
    )

    return {
        "version": prompt_version,
        "usage": usage_totals,
        "calibration": calibration,
        "perturbations": perturbations,
        "stability": stability,
        "gates": gates,
        "case_results": _serialize_results(primary_results),
    }


async def main_async(args: argparse.Namespace) -> int:
    llm = LLMClient(model=args.model) if args.model else LLMClient()
    if not llm.is_configured:
        print("错误：未配置 LLM API Key（请检查 backend/.env 的 DEEPSEEK_API_KEY）", file=sys.stderr)
        return 2

    anchors_path = Path(args.anchors)
    if not anchors_path.is_absolute():
        anchors_path = (Path.cwd() / anchors_path).resolve()
    cases = load_anchor_cases(anchors_path)
    stability_count = sum(1 for c in cases if c.stability_subset)

    active_model = args.model or settings.DEFAULT_LLM_MODEL
    meta: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"),
        "model": active_model,
        "anchors_path": str(anchors_path.name),
        "anchor_count": len(cases),
        "stability_subset_count": stability_count or min(10, len(cases)),
        "stability_repeats": args.stability_repeats,
        "pass_threshold": args.pass_threshold,
    }

    version_reports: list[dict[str, Any]] = []
    for version in args.versions:
        rep = await _run_version(
            prompt_version=version,
            cases=cases,
            metrics=args.metrics,
            stability_repeats=args.stability_repeats,
            concurrency=args.concurrency,
            model=args.model,
            pass_threshold=args.pass_threshold,
        )
        version_reports.append(rep)

    payload = {"meta": meta, "versions": version_reports}
    if args.output_json:
        out_json = Path(args.output_json)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写入 JSON 结果：{out_json}")

    if args.output_md:
        out_md = Path(args.output_md)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        md_text = render_markdown_report(meta, version_reports)
        out_md.write_text(md_text, encoding="utf-8")
        print(f"已写入 Markdown 报告：{out_md}")

    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Phase 4 阶段 0：RAG Judge 自检与版本对比脚本")
    parser.add_argument(
        "--versions",
        nargs="+",
        default=["v1.0.0", "v1.2.5"],
        help="要对比的 Judge Prompt 版本（默认：v1.0.0 v1.2.5）",
    )
    parser.add_argument(
        "--metrics",
        nargs="+",
        default=["answer_correctness", "answer_relevancy", "faithfulness"],
        choices=["answer_correctness", "answer_relevancy", "faithfulness"],
        help="要执行的 Judge 指标列表",
    )
    parser.add_argument(
        "--anchors",
        default=str(DEFAULT_ANCHORS),
        help="人工金标锚点集 JSON 文件路径",
    )
    parser.add_argument(
        "--stability-repeats",
        type=int,
        default=3,
        help="稳定性实验重复次数（默认 3）",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=6,
        help="并发 LLM 请求数上限（默认 6）",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="可选模型 ID（用于异构模型防偏测试，未指定则读 DEFAULT_LLM_MODEL）",
    )
    parser.add_argument(
        "--pass-threshold",
        type=float,
        default=0.7,
        help="Pass/Fail 二分类分数阈值（默认 0.7）",
    )
    parser.add_argument(
        "--output-json",
        default=None,
        help="完整 JSON 结果输出路径",
    )
    parser.add_argument(
        "--output-md",
        default=None,
        help="Markdown 中文定标报告输出路径",
    )
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async(parse_args())))
