"""Phase 4 阶段 3：外部 RAG 端到端金标与灵敏度验证 CLI 脚本。

支持两种运行模式：
- ``--mode offline``：使用基准集内置 Oracle 分数，零网络与零 LLM 费用验证规则引擎与 5 项门禁；
- ``--mode live``：通过真实 ``HttpGenericRAGAdapter``（基于 ``httpx.MockTransport`` 模拟被测第三方接口）
  获取响应与上下文，并调用真实 ``judge_trace(None, ..., prompt_version="v1.2.5")`` 完成端到端实测。

示例：
    python scripts/run_external_e2e_validation.py --mode live ^
        --output-json tests/prompt/golden_outputs/external_e2e_validation_v1.json ^
        --output-md ../docs/04-development/28-Phase4-阶段3-外部端到端金标与灵敏度验证报告.md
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

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.rag_judge_agent import RagJudgeAgent  # noqa: E402
from app.application.external_e2e_benchmark import (  # noqa: E402
    evaluate_external_e2e_benchmark,
    load_external_e2e_benchmark,
    render_external_e2e_report_md,
)
from app.core.config import settings  # noqa: E402
from app.core.llm import LLMClient  # noqa: E402
from app.models import QaDatasetItem, RagTrace  # noqa: E402
from app.schemas.agents.rag_judge import RagJudgeMetric  # noqa: E402
from app.services.rag.http_generic import (  # noqa: E402
    HttpGenericRAGAdapter,
    HttpTargetRuntimeConfig,
)
from app.services.rag_judge_service import JudgeOutcome, judge_trace  # noqa: E402

DEFAULT_FIXTURE = BACKEND_DIR / "tests" / "fixtures" / "rag_external_e2e_golden_v1.json"


async def _run_live_version(
    benchmark: dict[str, Any],
    *,
    version_key: str,
    prompt_version: str,
    model: str | None,
    concurrency: int,
) -> dict[str, dict[str, dict[str, Any]]]:
    """用真实 HttpGenericRAGAdapter + 真实 LLM Judge 执行一个快照版本。"""
    cases = list(benchmark["cases"])
    by_query = {str(c["query"]): c for c in cases}

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        q = str(body.get("query") or "")
        case = by_query[q]
        snap = case["versions"][version_key]
        return httpx.Response(
            200,
            json={
                "data": {
                    "answer": snap["answer"],
                    "contexts": snap.get("contexts") or [],
                }
            },
        )

    settings.RAG_TARGET_ALLOWED_HOSTS = "mock.external-rag.local"
    transport = httpx.MockTransport(_handler)
    cfg = HttpTargetRuntimeConfig(
        target_id=f"e2e-{version_key}",
        target_name=f"external-{version_key}",
        endpoint_url="https://mock.external-rag.local/v1/chat",
        http_method="POST",
        headers={},
        request_template={"query": "{{query}}"},
        response_format="json",
        answer_path="data.answer",
        contexts_path="data.contexts",
        context_field_map={"content": "content", "score": "score"},
        sse_event_filter=None,
        timeout_seconds=15.0,
        max_retries=0,
    )
    adapter = HttpGenericRAGAdapter(cfg, transport=transport)
    llm_override = LLMClient(model=model) if model else None

    def _agent_factory(metric: RagJudgeMetric) -> RagJudgeAgent:
        return RagJudgeAgent(metric, llm=llm_override, prompt_version=prompt_version)

    sem = asyncio.Semaphore(max(1, concurrency))
    user_id = uuid.uuid4()
    results: dict[str, dict[str, dict[str, Any]]] = {}

    async def _eval_one(case: dict[str, Any]) -> None:
        item_key = str(case["item_key"])
        rag_res = await adapter.query(str(case["query"]))
        trace = RagTrace(
            id=uuid.uuid4(),
            user_id=user_id,
            adapter="http_target",
            mode="query",
            context_source=rag_res.context_source,
            query=rag_res.query,
            answer=rag_res.answer,
            status="success",
            retrieved_contexts=[
                {"content": ctx.content, "score": ctx.score, "rank": idx}
                for idx, ctx in enumerate(rag_res.contexts, start=1)
            ],
        )
        item = QaDatasetItem(
            id=uuid.uuid4(),
            version_id=uuid.uuid4(),
            item_key=item_key,
            query=str(case["query"]),
            gold_answer=str(case.get("gold_answer") or ""),
            gold_evidence=list(case.get("gold_evidence") or []),
            item_metadata={
                "probe_type": case.get("probe_type"),
                "expected_behavior": case.get("expected_behavior"),
            },
        )
        metrics: list[RagJudgeMetric] = ["answer_correctness", "answer_relevancy", "faithfulness"]
        async with sem:
            outcomes: list[JudgeOutcome] = await judge_trace(
                None,
                trace=trace,
                item=item,
                metrics=metrics,
                agent_factory=_agent_factory,
                prompt_version=prompt_version,
            )
        results[item_key] = {
            out.metric_name: {
                "metric_name": out.metric_name,
                "status": out.status,
                "score": out.score,
                "skipped_reason": out.skipped_reason,
                "invalid_reason": out.invalid_reason,
                "details": dict(out.details or {}),
            }
            for out in outcomes
        }

    try:
        await asyncio.gather(*(_eval_one(case) for case in cases))
    finally:
        await adapter.aclose()
    return results


async def main_async(args: argparse.Namespace) -> int:
    benchmark = load_external_e2e_benchmark(Path(args.fixture))
    started = time.perf_counter()

    judge_outputs_by_version: dict[str, Any] | None = None
    active_model = "oracle"
    if args.mode == "live":
        llm = LLMClient(model=args.model) if args.model else LLMClient()
        if not llm.is_configured:
            print("错误：--mode live 需要配置 LLM API Key（请检查 backend/.env）", file=sys.stderr)
            return 2
        active_model = args.model or settings.DEFAULT_LLM_MODEL
        judge_outputs_by_version = {}
        for vkey in ("v1_blackbox", "v1_graybox", "v2_remediated_graybox"):
            print(f"[live:{args.prompt_version}] 开始运行 {vkey} ({len(benchmark['cases'])} 题)...")
            judge_outputs_by_version[vkey] = await _run_live_version(
                benchmark,
                version_key=vkey,
                prompt_version=args.prompt_version,
                model=args.model,
                concurrency=args.concurrency,
            )

    report = evaluate_external_e2e_benchmark(
        benchmark, judge_outputs_by_version=judge_outputs_by_version
    )
    elapsed = round(time.perf_counter() - started, 2)
    report["meta"] = {
        "generated_at": datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"),
        "mode": args.mode,
        "model": active_model,
        "prompt_version": args.prompt_version,
        "elapsed_seconds": elapsed,
    }

    if args.output_json:
        out_json = Path(args.output_json)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写入 JSON：{out_json}")

    if args.output_md:
        out_md = Path(args.output_md)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(render_external_e2e_report_md(report), encoding="utf-8")
        print(f"已写入 Markdown：{out_md}")

    print(
        f"Phase 4 Stage 3 [{args.mode}] 完成（{elapsed}s）: overall_passed={report['overall_passed']}"
    )
    for gname, gval in report["gates"].items():
        print(f"  - {gname}: passed={gval['passed']}")
    return 0 if report["overall_passed"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 4 Stage 3 外部端到端与灵敏度验证")
    parser.add_argument("--fixture", default=str(DEFAULT_FIXTURE))
    parser.add_argument("--mode", choices=("offline", "live"), default="offline")
    parser.add_argument("--prompt-version", default=settings.RAG_JUDGE_PROMPT_VERSION)
    parser.add_argument("--model", default=None)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--output-json", default="")
    parser.add_argument("--output-md", default="")
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
