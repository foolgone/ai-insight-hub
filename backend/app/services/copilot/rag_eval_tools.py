"""RAG 评测模块 Copilot 只读工具集（Phase 5A）。"""
from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PaginationParams
from app.models import QaDatasetItem, RagEvaluationResult, RagEvaluationRun, User
from app.ports.copilot import CopilotToolPort, CopilotToolResult, CopilotToolSpec
from app.repositories import knowledge_gaps as gaps_repo
from app.repositories import qa_dataset as qa_repo
from app.repositories import rag_evaluation as eval_repo
from app.repositories import rag_trace as trace_repo
from app.schemas.rag_evaluation import (
    RETRIEVAL_METRICS as _RETRIEVAL_METRICS_TUPLE,
    PromptTemplate,
    RetrievalMode,
    SynthesisMode,
)
from app.services.copilot.defaults import clip_text
from app.services.copilot.playground_probe import (
    MAX_PROBES_PER_TURN,
    SUPPORTED_PROBE_ADAPTERS,
    execute_playground_probe,
)
from app.services.rag_evaluation_service import TERMINAL_RUN_STATUSES, select_badcase_item_ids

RETRIEVAL_METRICS = frozenset(_RETRIEVAL_METRICS_TUPLE)


def _clip(text: str | None, limit: int = 260) -> str:
    return clip_text(text, limit)


def _detect_epistemic_boundary(
    run: RagEvaluationRun,
    results: list[RagEvaluationResult] | None = None,
) -> tuple[str, list[str]]:
    """识别当前 Run 的结论边界：有检索指标或 retrieve 模式为灰盒，否则黑盒。"""
    aggregate = run.aggregate or {}
    raw_metrics = aggregate.get("metrics") if isinstance(aggregate, dict) else None
    metrics: dict[str, Any] = raw_metrics if isinstance(raw_metrics, dict) else {}
    has_retrieval_agg = any(
        isinstance(metrics.get(m), dict)
        and (int(metrics[m].get("evaluated") or 0) > 0 or metrics[m].get("mean") is not None)
        for m in RETRIEVAL_METRICS
    )
    has_retrieval_rows = False
    if results:
        has_retrieval_rows = any(
            (r.metric_name in RETRIEVAL_METRICS or r.metric_name == "faithfulness")
            and r.status == "evaluated"
            for r in results
        )
    if run.execution_mode == "retrieve" or has_retrieval_agg or has_retrieval_rows:
        return "graybox_full", []
    return (
        "blackbox_only",
        [
            "禁止断言漏召回（missing retrieval）或知识切块太碎",
            "禁止归因于 Top-K 排序偏低或检索噪声干扰",
            "检索层原因必须标注「黑盒模式无法定位，需开启灰盒 citations 核查」",
        ],
    )


def _case_citation(
    *,
    run_id: uuid.UUID,
    item_id: uuid.UUID,
    item_key: str | None,
    scores: dict[str, float | None],
    root_cause: str | None = None,
) -> dict[str, Any]:
    key_label = item_key or str(item_id)[:8]
    short_scores = []
    for k, alias in (
        ("answer_correctness", "C"),
        ("faithfulness", "F"),
        ("answer_relevancy", "R"),
    ):
        val = scores.get(k)
        if isinstance(val, (int, float)):
            short_scores.append(f"{alias}={val:.2f}")
    score_str = " ".join(short_scores) if short_scores else "待核查"
    return {
        "kind": "rag_case",
        "id": str(item_id),
        "label": f"{key_label} · {score_str}",
        "meta": {
            "run_id": str(run_id),
            "item_key": key_label,
            "scores": scores,
            "root_cause": root_cause,
        },
    }


class RagEvalToolAdapter(CopilotToolPort):
    """绑定单个评测 Run（及可选对比基线 Run）的只读调优工具集。"""

    def __init__(
        self,
        *,
        session: AsyncSession,
        run: RagEvaluationRun,
        compare_run: RagEvaluationRun | None = None,
        sample_limit: int = 20,
        enable_hitl_actions: bool = False,
        user: User | None = None,
        allow_playground_probe: bool = True,
    ) -> None:
        self._session = session
        self._run = run
        self._compare_run = compare_run
        self._sample_limit = max(5, min(50, sample_limit))
        self._enable_hitl_actions = enable_hitl_actions
        self._user = user
        self._allow_playground_probe = allow_playground_probe
        self._probe_runs_used = 0
        self._results_cache: list[RagEvaluationResult] | None = None

    async def _load_results(self) -> list[RagEvaluationResult]:
        """同轮 ReAct 对话内复用当前 Run 结果，避免多工具调用重复查库。"""
        if self._results_cache is None:
            self._results_cache = await eval_repo.results_for_run(self._session, self._run.id)
        return self._results_cache

    def list_tools(self) -> tuple[CopilotToolSpec, ...]:
        readonly_list: list[CopilotToolSpec] = [
            CopilotToolSpec(
                name="get_run_summary",
                label="获取评测汇总与结论边界",
                description="读取当前 Run 的状态、适配器、检索/裁判配置快照、各指标均值与黑盒/灰盒结论边界。",
                parameters={"type": "object", "properties": {}},
            ),
            CopilotToolSpec(
                name="list_badcases",
                label="筛选低分 Badcase",
                description="按最低指标得分或人工根因标签筛选当前 Run 的典型低分样本并返回可点击证据。",
                parameters={
                    "type": "object",
                    "properties": {
                        "metric_name": {
                            "type": "string",
                            "description": (
                                "重点按哪个指标排序/过滤，如 answer_correctness / "
                                "faithfulness / context_recall"
                            ),
                        },
                        "max_score": {"type": "number", "description": "分数上限阈值（默认 0.7）"},
                        "root_cause": {"type": "string", "description": "人工标注根因过滤"},
                        "limit": {"type": "integer", "description": "返回样本数量上限"},
                    },
                },
            ),
            CopilotToolSpec(
                name="get_case_detail",
                label="查看单题原文与上下文",
                description="按 dataset_item_id（UUID）或 item_key 查看题目、标准答案、金标证据、模型回答、检索片段与 Judge 评语。",
                parameters={
                    "type": "object",
                    "properties": {
                        "item_id_or_key": {
                            "type": "string",
                            "description": "样本 UUID 或 item_key（如 Q001）",
                        }
                    },
                    "required": ["item_id_or_key"],
                },
            ),
            CopilotToolSpec(
                name="compare_runs",
                label="对比基线 Run 差异",
                description="将当前 Run 与对比基线（默认取上下文基线、parent_run 或同数据集上一轮已完成 Run）做指标及逐题涨跌对比。",
                parameters={
                    "type": "object",
                    "properties": {
                        "baseline_run_id": {
                            "type": "string",
                            "description": "可选基线 Run UUID，不传则自动选取对比基线",
                        }
                    },
                },
            ),
            CopilotToolSpec(
                name="get_calibration_and_gaps",
                label="查询人工复核与知识缺口",
                description="汇总当前 Run 的人工复核根因分布、Judge 校准偏差及关联数据源未关闭的知识缺口。",
                parameters={"type": "object", "properties": {}},
            ),
        ]
        if (
            self._allow_playground_probe
            and self._user is not None
            and self._run.adapter in SUPPORTED_PROBE_ADAPTERS
        ):
            readonly_list.append(
                CopilotToolSpec(
                    name="run_playground_probe",
                    label="Playground 实测调参对比",
                    description=(
                        "挑选 1 道代表性 Badcase，在相同数据集金标下试跑 1–3 组参数组合（如 top_k / "
                        "temperature / prompt_template / system_prompt / retrieval_mode），"
                        "返回真实分数涨跌、新旧回答对比与推荐赢家（单轮最多 3 组）。"
                    ),
                    parameters={
                        "type": "object",
                        "properties": {
                            "item_id_or_key": {
                                "type": "string",
                                "description": "代表性 Badcase 的 UUID 或 item_key（如 Q001）",
                            },
                            "variants": {
                                "type": "array",
                                "description": "1–3 组对比参数方案",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "label": {
                                            "type": "string",
                                            "description": "方案标签，如 方案A: top_k=10",
                                        },
                                        "top_k": {"type": "integer"},
                                        "retrieval_mode": {
                                            "type": "string",
                                            "enum": ["hybrid", "vector", "keyword"],
                                        },
                                        "hybrid_alpha": {"type": "number"},
                                        "score_threshold": {"type": "number"},
                                        "synthesis_mode": {
                                            "type": "string",
                                            "enum": ["extractive", "llm"],
                                        },
                                        "temperature": {"type": "number"},
                                        "prompt_template": {
                                            "type": "string",
                                            "enum": ["strict_grounded", "concise_cs", "custom"],
                                        },
                                        "system_prompt": {"type": "string"},
                                    },
                                    "required": ["label"],
                                },
                            },
                        },
                        "required": ["item_id_or_key", "variants"],
                    },
                )
            )
        readonly_tools = tuple(readonly_list)
        if not self._enable_hitl_actions:
            return readonly_tools
        hitl_tools = (
            CopilotToolSpec(
                name="propose_rerun_badcases",
                label="生成 Badcase 专项重跑确认卡片",
                description=("根据诊断结论生成可编辑的 Badcase 专项重跑草案卡片（仅生成确认卡片，不会立即入队）。"),
                parameters={
                    "type": "object",
                    "properties": {
                        "scope": {
                            "type": "string",
                            "enum": ["both", "gate_failed", "review_failed"],
                            "description": "回归范围（默认 both）",
                        },
                        "item_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "可选显式指定的 dataset_item_id 列表",
                        },
                        "top_k": {"type": "integer", "description": "建议 top_k（1–50）"},
                        "retrieval_mode": {
                            "type": "string",
                            "enum": ["hybrid", "vector", "keyword"],
                            "description": "检索模式（仅灰盒/内置可生效）",
                        },
                        "hybrid_alpha": {"type": "number", "description": "混合检索权重（0–1）"},
                        "score_threshold": {"type": "number", "description": "分数阈值（0–1）"},
                        "synthesis_mode": {
                            "type": "string",
                            "enum": ["extractive", "llm"],
                        },
                        "temperature": {"type": "number", "description": "生成温度（0–1）"},
                        "prompt_template": {
                            "type": "string",
                            "enum": ["strict_grounded", "concise_cs", "custom"],
                        },
                        "system_prompt": {"type": "string", "description": "自定义系统提示词"},
                        "reason": {"type": "string", "description": "建议说明"},
                    },
                },
            ),
            CopilotToolSpec(
                name="propose_add_qa_draft_items",
                label="生成补充考题草稿确认卡片",
                description=("生成待人工确认的新增 QA 考题（正常问答/拒答/边界探针）卡片，确认后写入当前数据集的 draft 版本。"),
                parameters={
                    "type": "object",
                    "properties": {
                        "items": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "query": {"type": "string"},
                                    "gold_answer": {"type": "string"},
                                    "expected_behavior": {
                                        "type": "string",
                                        "enum": ["answer", "abstain"],
                                    },
                                    "probe_type": {"type": "string"},
                                    "category": {"type": "string"},
                                    "difficulty": {"type": "string"},
                                    "gold_evidence_text": {"type": "string"},
                                },
                                "required": ["query"],
                            },
                            "description": "1–10 条建议补充的考题",
                        },
                        "reason": {"type": "string", "description": "补充理由"},
                    },
                    "required": ["items"],
                },
            ),
            CopilotToolSpec(
                name="propose_record_knowledge_gap",
                label="生成登记知识缺口确认卡片",
                description="针对确定存在知识盲区的 Badcase 生成登记知识缺口确认卡片，确认后写入知识盲区台账。",
                parameters={
                    "type": "object",
                    "properties": {
                        "item_id": {"type": "string", "description": "对应的 dataset_item_id（UUID）"},
                        "priority": {
                            "type": "string",
                            "enum": ["high", "medium", "low"],
                            "description": "优先级（默认 high）",
                        },
                        "reason": {"type": "string", "description": "缺口判断依据"},
                    },
                    "required": ["item_id"],
                },
            ),
        )
        return readonly_tools + hitl_tools

    async def execute(self, name: str, arguments: dict[str, Any]) -> CopilotToolResult:
        if name == "get_run_summary":
            return await self._run_summary()
        if name == "list_badcases":
            return await self._list_badcases(arguments)
        if name == "get_case_detail":
            return await self._case_detail(arguments)
        if name == "compare_runs":
            return await self._compare_runs(arguments)
        if name == "get_calibration_and_gaps":
            return await self._calibration_and_gaps()
        if name == "run_playground_probe":
            if not self._allow_playground_probe or self._user is None:
                return CopilotToolResult(
                    summary="当前会话未启用对话内 Playground 实测功能",
                    data={"error": "playground probe disabled"},
                    is_error=True,
                )
            remaining = MAX_PROBES_PER_TURN - self._probe_runs_used
            res, consumed = await execute_playground_probe(
                self._session,
                user=self._user,
                run=self._run,
                args=arguments,
                remaining_budget=remaining,
                detect_boundary_fn=_detect_epistemic_boundary,
            )
            self._probe_runs_used += consumed
            return res
        if name.startswith("propose_"):
            if not self._enable_hitl_actions:
                return CopilotToolResult(
                    summary="当前为只读模式，禁止生成动作卡片",
                    data={"error": "hitl actions disabled in readonly mode"},
                    is_error=True,
                )
            if name == "propose_rerun_badcases":
                return await self._propose_rerun_badcases(arguments)
            if name == "propose_add_qa_draft_items":
                return await self._propose_add_qa_draft_items(arguments)
            if name == "propose_record_knowledge_gap":
                return await self._propose_record_knowledge_gap(arguments)
        return CopilotToolResult(
            summary=f"未知工具：{name}",
            data={"error": f"unknown tool: {name}"},
            is_error=True,
        )

    async def build_fallback_context(self) -> dict[str, Any]:
        summary = await self._run_summary()
        badcases = await self._list_badcases(
            {"max_score": 0.75, "limit": min(10, self._sample_limit)}
        )
        cal = await self._calibration_and_gaps()
        return {
            "summary": summary.data,
            "badcases": badcases.data.get("items", []),
            "calibration_and_gaps": cal.data,
        }

    async def _run_summary(self) -> CopilotToolResult:
        results = await self._load_results()
        boundary, forbidden = _detect_epistemic_boundary(self._run, results)
        data = {
            "run_id": str(self._run.id),
            "dataset_name": self._run.dataset_name,
            "status": self._run.status,
            "execution_mode": self._run.execution_mode,
            "adapter": self._run.adapter,
            "epistemic_boundary": boundary,
            "forbidden_claims": forbidden,
            "counts": {
                "total": self._run.total_items,
                "evaluated": self._run.evaluated_items,
                "failed": self._run.failed_items,
                "invalid": self._run.invalid_items,
                "skipped": self._run.skipped_items,
            },
            "retrieval_config": self._run.retrieval_config,
            "aggregate": self._run.aggregate or {},
            "compare_baseline_run_id": str(self._compare_run.id) if self._compare_run else None,
        }
        return CopilotToolResult(
            summary=(
                f"{self._run.dataset_name}（{boundary}），"
                f"共 {self._run.total_items} 题，已评 {self._run.evaluated_items} 题"
            ),
            data=data,
        )

    async def _list_badcases(self, args: dict[str, Any]) -> CopilotToolResult:
        results = await self._load_results()
        reviews = await eval_repo.list_case_reviews(self._session, self._run.id)
        review_by_item = {r.dataset_item_id: r for r in reviews}

        metric_filter = (args.get("metric_name") or "").strip() or None
        raw_max = args.get("max_score")
        max_score = float(raw_max) if isinstance(raw_max, (int, float)) else 0.7
        root_cause_filter = (args.get("root_cause") or "").strip() or None
        req_limit = args.get("limit")
        limit = min(
            int(req_limit) if isinstance(req_limit, int) and req_limit > 0 else 12,
            self._sample_limit,
        )

        grouped: dict[uuid.UUID, dict[str, Any]] = defaultdict(
            lambda: {"scores": {}, "statuses": {}, "failed_or_invalid": False}
        )
        for row in results:
            bucket = grouped[row.dataset_item_id]
            bucket["scores"][row.metric_name] = row.score
            bucket["statuses"][row.metric_name] = row.status
            if row.status in ("failed", "invalid"):
                bucket["failed_or_invalid"] = True

        candidates: list[tuple[float, uuid.UUID, dict[str, Any]]] = []
        for item_id, info in grouped.items():
            rev = review_by_item.get(item_id)
            if root_cause_filter and (rev is None or rev.root_cause != root_cause_filter):
                continue
            scores: dict[str, float | None] = info["scores"]
            if metric_filter:
                target_score = scores.get(metric_filter)
                if target_score is None and not info["failed_or_invalid"]:
                    continue
                rank_score = float(target_score) if target_score is not None else -1.0
            else:
                numeric = [float(v) for v in scores.values() if isinstance(v, (int, float))]
                rank_score = (
                    min(numeric) if numeric else (-1.0 if info["failed_or_invalid"] else 1.0)
                )
            if (
                rank_score <= max_score
                or info["failed_or_invalid"]
                or (rev and rev.verdict == "fail")
            ):
                candidates.append((rank_score, item_id, info))

        candidates.sort(key=lambda x: x[0])
        selected = candidates[:limit]
        item_map = await qa_repo.get_items_by_ids(self._session, [c[1] for c in selected])

        items_out: list[dict[str, Any]] = []
        citations: list[dict[str, Any]] = []
        for rank_score, item_id, info in selected:
            qa_item = item_map.get(item_id)
            rev = review_by_item.get(item_id)
            item_key = qa_item.item_key if qa_item else str(item_id)[:8]
            meta = qa_item.item_metadata if qa_item else {}
            items_out.append(
                {
                    "dataset_item_id": str(item_id),
                    "item_key": item_key,
                    "query": _clip(qa_item.query, 180) if qa_item else "",
                    "expected_behavior": meta.get("expected_behavior")
                    if isinstance(meta, dict)
                    else None,
                    "category": qa_item.category if qa_item else None,
                    "min_score": None if rank_score < 0 else round(rank_score, 3),
                    "scores": info["scores"],
                    "review_verdict": rev.verdict if rev else None,
                    "root_cause": rev.root_cause if rev else None,
                    "symptom_tag": rev.symptom_tag if rev else None,
                }
            )
            citations.append(
                _case_citation(
                    run_id=self._run.id,
                    item_id=item_id,
                    item_key=item_key,
                    scores=info["scores"],
                    root_cause=rev.root_cause if rev else None,
                )
            )

        return CopilotToolResult(
            summary=f"命中 {len(candidates)} 条待优化样本，返回最严重前 {len(items_out)} 条",
            data={"total_matched": len(candidates), "items": items_out},
            citations=tuple(citations),
        )

    async def _case_detail(self, args: dict[str, Any]) -> CopilotToolResult:
        raw_ref = str(args.get("item_id_or_key") or "").strip()
        if not raw_ref:
            return CopilotToolResult(
                summary="缺少 item_id_or_key 参数",
                data={"error": "missing item_id_or_key"},
                is_error=True,
            )
        qa_item = None
        try:
            item_uuid = uuid.UUID(raw_ref)
            qa_item = await qa_repo.get_item(self._session, item_uuid)
        except ValueError:
            qa_item = await qa_repo.get_item_by_key(
                self._session, version_id=self._run.dataset_version_id, item_key=raw_ref
            )
        if qa_item is None or qa_item.version_id != self._run.dataset_version_id:
            return CopilotToolResult(
                summary=f"未找到样本 {raw_ref}",
                data={"error": "case not found"},
                is_error=True,
            )

        results = await eval_repo.results_for_item(
            self._session, run_id=self._run.id, dataset_item_id=qa_item.id
        )
        trace_id = next((r.trace_id for r in results if r.trace_id is not None), None)
        trace = await trace_repo.get_trace(self._session, trace_id) if trace_id else None
        review = await eval_repo.get_case_review(
            self._session, run_id=self._run.id, dataset_item_id=qa_item.id
        )

        scores = {r.metric_name: r.score for r in results}
        metric_details = [
            {
                "metric": r.metric_name,
                "status": r.status,
                "score": r.score,
                "skipped_reason": r.skipped_reason,
                "invalid_reason": r.invalid_reason,
                "reason": _clip(
                    (r.details or {}).get("reason") if isinstance(r.details, dict) else "", 240
                ),
            }
            for r in results
        ]
        contexts = []
        if trace and trace.retrieved_contexts:
            for ctx in trace.retrieved_contexts[:6]:
                if isinstance(ctx, dict):
                    contexts.append(
                        {
                            "rank": ctx.get("rank"),
                            "score": ctx.get("score"),
                            "content": _clip(str(ctx.get("content") or ""), 280),
                        }
                    )

        data = {
            "dataset_item_id": str(qa_item.id),
            "item_key": qa_item.item_key,
            "query": qa_item.query,
            "gold_answer": _clip(qa_item.gold_answer, 500),
            "gold_evidence": [
                _clip(str(ev.get("evidence_text") or ""), 240)
                for ev in (qa_item.gold_evidence or [])[:5]
                if isinstance(ev, dict)
            ],
            "answer": _clip(trace.answer, 600) if trace else None,
            "context_source": trace.context_source if trace else "none",
            "retrieved_contexts": contexts,
            "metrics": metric_details,
            "human_review": (
                {
                    "verdict": review.verdict,
                    "root_cause": review.root_cause,
                    "symptom_tag": review.symptom_tag,
                    "human_score": review.human_score,
                    "note": review.note,
                }
                if review
                else None
            ),
        }
        return CopilotToolResult(
            summary=f"已读取 {qa_item.item_key} 的问答、证据与 Judge 明细",
            data=data,
            citations=(
                _case_citation(
                    run_id=self._run.id,
                    item_id=qa_item.id,
                    item_key=qa_item.item_key,
                    scores=scores,
                    root_cause=review.root_cause if review else None,
                ),
            ),
        )

    async def _resolve_baseline(self, baseline_run_id: str | None) -> RagEvaluationRun | None:
        if baseline_run_id:
            try:
                bid = uuid.UUID(baseline_run_id)
                candidate = await eval_repo.get_run(self._session, bid)
                if (
                    candidate
                    and candidate.user_id == self._run.user_id
                    and candidate.id != self._run.id
                ):
                    return candidate
            except ValueError:
                return None
        if self._compare_run is not None:
            return self._compare_run
        if self._run.parent_run_id is not None:
            parent = await eval_repo.get_run(self._session, self._run.parent_run_id)
            if parent is not None:
                return parent
        runs, _ = await eval_repo.list_runs(
            self._session,
            user_id=self._run.user_id,
            dataset_id=self._run.dataset_id,
            dataset_version_id=None,
            status="completed",
            execution_mode=None,
            adapter=None,
            parent_run_id=None,
            params=PaginationParams(page=1, limit=5, sort="-created_at"),
        )
        for cand in runs:
            if cand.id != self._run.id:
                return cand
        return None

    async def _compare_runs(self, args: dict[str, Any]) -> CopilotToolResult:
        baseline = await self._resolve_baseline(args.get("baseline_run_id"))
        if baseline is None:
            return CopilotToolResult(
                summary="暂无可对比的基线 Run",
                data={"available": False, "reason": "no completed baseline run found"},
            )

        cur_metrics = (self._run.aggregate or {}).get("metrics") or {}
        base_metrics = (baseline.aggregate or {}).get("metrics") or {}
        deltas: dict[str, dict[str, float | None]] = {}
        for metric_name in sorted(set(cur_metrics) | set(base_metrics)):
            cur_mean = (cur_metrics.get(metric_name) or {}).get("mean")
            base_mean = (base_metrics.get(metric_name) or {}).get("mean")
            diff = (
                round(float(cur_mean) - float(base_mean), 4)
                if isinstance(cur_mean, (int, float)) and isinstance(base_mean, (int, float))
                else None
            )
            deltas[metric_name] = {"baseline": base_mean, "current": cur_mean, "delta": diff}

        # 计算逐题涨跌
        cur_rows = await self._load_results()
        base_rows = await eval_repo.results_for_run(self._session, baseline.id)
        cur_map = {
            (r.dataset_item_id, r.metric_name): r.score for r in cur_rows if r.score is not None
        }
        base_map = {
            (r.dataset_item_id, r.metric_name): r.score for r in base_rows if r.score is not None
        }
        item_deltas: dict[uuid.UUID, list[float]] = defaultdict(list)
        for key, c_score in cur_map.items():
            if key in base_map:
                item_deltas[key[0]].append(float(c_score) - float(base_map[key]))
        avg_diffs = [(sum(vals) / len(vals), iid) for iid, vals in item_deltas.items() if vals]
        regressed = sorted(avg_diffs, key=lambda x: x[0])[:5]
        improved = sorted(avg_diffs, key=lambda x: x[0], reverse=True)[:5]

        touched_ids = [iid for _, iid in regressed + improved]
        item_map = await qa_repo.get_items_by_ids(self._session, touched_ids)

        def _fmt(entries: list[tuple[float, uuid.UUID]]) -> list[dict[str, Any]]:
            out = []
            for d, iid in entries:
                it = item_map.get(iid)
                out.append(
                    {
                        "dataset_item_id": str(iid),
                        "item_key": it.item_key if it else str(iid)[:8],
                        "query": _clip(it.query, 120) if it else "",
                        "avg_delta": round(d, 4),
                    }
                )
            return out

        citations = []
        for d, iid in regressed[:3]:
            if d < 0:
                it = item_map.get(iid)
                citations.append(
                    {
                        "kind": "rag_case",
                        "id": str(iid),
                        "label": f"{it.item_key if it else str(iid)[:8]} · 退化 {d:+.2f}",
                        "meta": {"run_id": str(self._run.id)},
                    }
                )

        return CopilotToolResult(
            summary=f"已对比基线 Run {str(baseline.id)[:8]}（{len(deltas)} 项指标）",
            data={
                "available": True,
                "baseline_run_id": str(baseline.id),
                "baseline_created_at": baseline.created_at.isoformat()
                if baseline.created_at
                else None,
                "metric_deltas": deltas,
                "top_regressed": _fmt(regressed),
                "top_improved": _fmt(improved),
            },
            citations=tuple(citations),
        )

    async def _calibration_and_gaps(self) -> CopilotToolResult:
        reviews = await eval_repo.list_case_reviews(self._session, self._run.id)
        root_counts: dict[str, int] = defaultdict(int)
        verdict_counts: dict[str, int] = defaultdict(int)
        for rev in reviews:
            verdict_counts[rev.verdict] += 1
            if rev.root_cause:
                root_counts[rev.root_cause] += 1

        gap_counts: dict[str, int] = {}
        raw_ds = (self._run.retrieval_config or {}).get("datasource_id")
        ds_id: uuid.UUID | None = None
        if raw_ds:
            try:
                ds_id = uuid.UUID(str(raw_ds))
            except ValueError:
                ds_id = None
        if ds_id is None and self._user is not None:
            from app.services import datasource_service

            ds_id = await datasource_service.resolve_kb_datasource_id(
                self._session, user=self._user
            )
        if ds_id is not None:
            gap_counts = await gaps_repo.count_by_status(self._session, ds_id)

        return CopilotToolResult(
            summary=f"人工复核 {len(reviews)} 条，关联知识缺口统计 {sum(gap_counts.values())} 条",
            data={
                "review_total": len(reviews),
                "verdicts": dict(verdict_counts),
                "root_causes": dict(root_counts),
                "knowledge_gaps": gap_counts,
            },
        )

    async def _propose_rerun_badcases(self, args: dict[str, Any]) -> CopilotToolResult:
        if self._run.status not in TERMINAL_RUN_STATUSES:
            return CopilotToolResult(
                summary="原评测尚未结束，暂不可生成重跑草案",
                data={"error": "run not terminal", "status": self._run.status},
                is_error=True,
            )

        scope = str(args.get("scope") or "both")
        if scope not in ("both", "gate_failed", "review_failed"):
            scope = "both"

        explicit_ids: list[uuid.UUID] | None = None
        raw_ids = args.get("item_ids")
        if isinstance(raw_ids, list) and raw_ids:
            parsed_ids: list[uuid.UUID] = []
            for raw in raw_ids:
                try:
                    parsed_ids.append(uuid.UUID(str(raw)))
                except ValueError:
                    return CopilotToolResult(
                        summary=f"无效的 item_id：{raw}",
                        data={"error": "invalid UUID"},
                        is_error=True,
                    )
            explicit_ids = parsed_ids

        results = await self._load_results()
        reviews = await eval_repo.list_case_reviews(self._session, self._run.id)
        try:
            selected_ids = select_badcase_item_ids(
                self._run,
                results,
                reviews,
                scope=scope,
                explicit_item_ids=explicit_ids,
            )
        except Exception as exc:  # noqa: BLE001
            return CopilotToolResult(
                summary=f"筛选 Badcase 失败：{exc}",
                data={"error": str(exc)},
                is_error=True,
            )

        if not selected_ids:
            return CopilotToolResult(
                summary="当前 Run 没有命中可重跑的 Badcase",
                data={"error": "no matching badcases", "scope": scope},
                is_error=True,
            )

        boundary, _ = _detect_epistemic_boundary(self._run, results)
        item_map = await qa_repo.get_items_by_ids(self._session, selected_ids[:6])
        sample_keys = [
            item_map[iid].item_key if iid in item_map else str(iid)[:8] for iid in selected_ids[:6]
        ]

        payload: dict[str, Any] = {"scope": scope}
        if explicit_ids:
            payload["item_ids"] = [str(iid) for iid in selected_ids]

        if isinstance(args.get("top_k"), int) and 1 <= args["top_k"] <= 50:
            payload["top_k"] = args["top_k"]
        if (
            isinstance(args.get("temperature"), (int, float))
            and 0 <= float(args["temperature"]) <= 1
        ):
            payload["temperature"] = round(float(args["temperature"]), 2)
        if args.get("synthesis_mode") in ("extractive", "llm"):
            val_syn: SynthesisMode = args["synthesis_mode"]
            payload["synthesis_mode"] = val_syn
        if args.get("prompt_template") in ("strict_grounded", "concise_cs", "custom"):
            val_tpl: PromptTemplate = args["prompt_template"]
            payload["prompt_template"] = val_tpl
        if isinstance(args.get("system_prompt"), str) and args["system_prompt"].strip():
            payload["system_prompt"] = args["system_prompt"].strip()[:2000]

        boundary_note: str | None = None
        if boundary == "blackbox_only":
            if any(
                args.get(k) is not None
                for k in ("retrieval_mode", "hybrid_alpha", "score_threshold")
            ):
                boundary_note = "黑盒模式下已忽略外部系统不可见的检索内部参数（retrieval_mode/alpha/threshold）"
        else:
            if args.get("retrieval_mode") in ("hybrid", "vector", "keyword"):
                val_ret: RetrievalMode = args["retrieval_mode"]
                payload["retrieval_mode"] = val_ret
            if (
                isinstance(args.get("hybrid_alpha"), (int, float))
                and 0 <= float(args["hybrid_alpha"]) <= 1
            ):
                payload["hybrid_alpha"] = round(float(args["hybrid_alpha"]), 2)
            if (
                isinstance(args.get("score_threshold"), (int, float))
                and 0 <= float(args["score_threshold"]) <= 1
            ):
                payload["score_threshold"] = round(float(args["score_threshold"]), 2)

        reason = _clip(str(args.get("reason") or "针对低分与失败样本调参专项回归"), 240)
        card = {
            "action_id": str(uuid.uuid4()),
            "action_type": "rerun_badcases",
            "title": f"发起 Badcase 专项重跑（{len(selected_ids)} 题）",
            "summary": reason,
            "status": "pending",
            "risk_level": "medium",
            "payload": payload,
            "preview": {
                "matched_count": len(selected_ids),
                "sample_item_keys": sample_keys,
                "epistemic_boundary": boundary,
                "boundary_note": boundary_note,
                "reason": reason,
            },
        }
        return CopilotToolResult(
            summary=f"已生成 Badcase 专项重跑确认卡片（命中 {len(selected_ids)} 题，待确认）",
            data={"action_card": card},
            action_cards=(card,),
        )

    async def _propose_add_qa_draft_items(self, args: dict[str, Any]) -> CopilotToolResult:
        raw_items = args.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            return CopilotToolResult(
                summary="items 不能为空",
                data={"error": "items required"},
                is_error=True,
            )

        normalized: list[dict[str, Any]] = []
        for entry in raw_items[:10]:
            if not isinstance(entry, dict):
                continue
            q = str(entry.get("query") or "").strip()
            if not q:
                continue
            eb = entry.get("expected_behavior")
            normalized.append(
                {
                    "query": q[:1000],
                    "gold_answer": str(entry.get("gold_answer") or "").strip()[:2000] or None,
                    "expected_behavior": eb if eb in ("answer", "abstain") else "answer",
                    "probe_type": str(entry.get("probe_type") or "").strip() or None,
                    "category": str(entry.get("category") or "").strip()[:80] or None,
                    "difficulty": str(entry.get("difficulty") or "").strip()[:20] or None,
                    "gold_evidence_text": str(entry.get("gold_evidence_text") or "").strip()[:2000]
                    or None,
                }
            )
        if not normalized:
            return CopilotToolResult(
                summary="未包含有效问题（query 不能为空）",
                data={"error": "no valid items"},
                is_error=True,
            )

        if self._run.dataset_id is None:
            return CopilotToolResult(
                summary="当前评测未绑定 QA 数据集，无法补充考题草稿",
                data={"error": "missing dataset_id"},
                is_error=True,
            )

        versions = await qa_repo.list_versions(self._session, self._run.dataset_id)
        draft = next((v for v in versions if v.status == "draft"), None)
        reason = _clip(str(args.get("reason") or "补充高频错题/拒答边界考题草稿"), 240)
        card = {
            "action_id": str(uuid.uuid4()),
            "action_type": "add_qa_draft_items",
            "title": f"补充 {len(normalized)} 条 QA 考题草稿",
            "summary": reason,
            "status": "pending",
            "risk_level": "low",
            "payload": {
                "dataset_id": str(self._run.dataset_id),
                "items": normalized,
            },
            "preview": {
                "dataset_name": self._run.dataset_name,
                "item_count": len(normalized),
                "has_existing_draft": draft is not None,
                "target_draft_version": draft.version if draft is not None else None,
                "will_create_draft": draft is None,
                "reason": reason,
            },
        }
        return CopilotToolResult(
            summary=f"已生成补充 {len(normalized)} 条考题草稿的确认卡片（待确认）",
            data={"action_card": card},
            action_cards=(card,),
        )

    async def _propose_record_knowledge_gap(self, args: dict[str, Any]) -> CopilotToolResult:
        raw_id = str(args.get("item_id") or "").strip()
        try:
            item_id = uuid.UUID(raw_id)
        except ValueError:
            return CopilotToolResult(
                summary="item_id 格式非法",
                data={"error": "invalid UUID"},
                is_error=True,
            )
        item: QaDatasetItem | None = await qa_repo.get_item(self._session, item_id)
        if item is None or item.version_id != self._run.dataset_version_id:
            return CopilotToolResult(
                summary="Case 条目不属于当前评测 Run",
                data={"error": "item not in run"},
                is_error=True,
            )
        priority = args.get("priority")
        if priority not in ("high", "medium", "low"):
            priority = "high"
        raw_ds = (self._run.retrieval_config or {}).get("datasource_id")
        reason = _clip(str(args.get("reason") or "评测发现知识库缺少对应口径，建议登记为知识缺口"), 240)
        card = {
            "action_id": str(uuid.uuid4()),
            "action_type": "record_knowledge_gap",
            "title": f"登记知识缺口 · {item.item_key}",
            "summary": reason,
            "status": "pending",
            "risk_level": "low",
            "payload": {
                "item_id": str(item.id),
                "priority": priority,
                "datasource_id": str(raw_ds) if raw_ds else None,
            },
            "preview": {
                "item_key": item.item_key,
                "query": _clip(item.query, 200),
                "reason": reason,
            },
        }
        return CopilotToolResult(
            summary=f"已生成登记知识缺口确认卡片（{item.item_key}，待确认）",
            data={"action_card": card},
            citations=(
                _case_citation(
                    run_id=self._run.id,
                    item_id=item.id,
                    item_key=item.item_key,
                    scores={},
                ),
            ),
            action_cards=(card,),
        )


__all__ = ["RagEvalToolAdapter"]
