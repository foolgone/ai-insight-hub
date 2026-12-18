"""RAG 评测助手对话内 Playground 实测求证模块（Phase 5C）。

设计约束（对齐 AGENTS.md）：
- 不直接写 ``sqlalchemy.select``，所有数据读取走 ``app/repositories``；
- 不 import ``app.composition`` 或 ``app.tasks``；
- 受单轮最大试跑次数（3 组）与单组 45s 超时保护，并通过 nested savepoint 隔离单组失败，
  确保不会破坏外层 SSE 对话事务或持久化状态。
"""
from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import QaDatasetItem, RagEvaluationRun, User
from app.ports.copilot import CopilotToolResult
from app.repositories import qa_dataset as qa_repo
from app.repositories import rag_evaluation as eval_repo
from app.repositories import rag_trace as trace_repo
from app.schemas.rag_evaluation import (
    JUDGE_METRICS,
    EvidenceMatchMode,
    ExecutionMode,
    PlaygroundAdapter,
    PrecisionMode,
    PromptTemplate,
    RagPlaygroundRequest,
    RetrievalMode,
    SynthesisMode,
)
from app.services import rag_playground_service

MAX_VARIANTS_PER_CALL = 3
MAX_PROBES_PER_TURN = 3
PER_VARIANT_TIMEOUT_SECONDS = 45.0
SUPPORTED_PROBE_ADAPTERS: tuple[str, ...] = (
    "knowledge_base",
    "http_target",
    "weknora",
    "mock",
)

_PRIMARY_METRIC_ORDER: tuple[str, ...] = (
    "answer_correctness",
    "faithfulness",
    "context_recall",
    "hit_rate",
    "answer_relevancy",
)


def _clip(text: str | None, limit: int = 240) -> str:
    raw = (text or "").strip()
    if len(raw) <= limit:
        return raw
    return raw[:limit] + "…"


def _safe_int(value: Any, *, default: int, low: int, high: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, parsed))


def _safe_float(value: Any, *, default: float, low: float, high: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, parsed))


def _parse_uuid(value: Any) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _pick_primary_metric(
    baseline_scores: dict[str, float],
    variants_out: list[dict[str, Any]],
) -> str:
    present: set[str] = set(baseline_scores)
    for var in variants_out:
        present.update((var.get("scores") or {}).keys())
    for name in _PRIMARY_METRIC_ORDER:
        if name in present:
            return name
    return next(iter(sorted(present)), "answer_correctness")


def _extract_changed_params(
    variant: dict[str, Any],
    *,
    is_blackbox: bool,
) -> tuple[dict[str, Any], bool]:
    changed: dict[str, Any] = {}
    ignored_internal = False
    for key in ("top_k", "synthesis_mode", "temperature", "prompt_template", "system_prompt"):
        if variant.get(key) is not None:
            changed[key] = variant[key]
    for key in ("retrieval_mode", "hybrid_alpha", "score_threshold"):
        if variant.get(key) is not None:
            if is_blackbox:
                ignored_internal = True
            else:
                changed[key] = variant[key]
    return changed, ignored_internal


async def _resolve_case_item(
    session: AsyncSession,
    *,
    run: RagEvaluationRun,
    item_id_or_key: str,
) -> QaDatasetItem | None:
    parsed_uuid = _parse_uuid(item_id_or_key)
    item: QaDatasetItem | None = None
    if parsed_uuid is not None:
        item = await qa_repo.get_item(session, parsed_uuid)
    else:
        item = await qa_repo.get_item_by_key(
            session, version_id=run.dataset_version_id, item_key=item_id_or_key
        )
    if item is None or item.version_id != run.dataset_version_id:
        return None
    return item


async def execute_playground_probe(
    session: AsyncSession,
    *,
    user: User,
    run: RagEvaluationRun,
    args: dict[str, Any],
    remaining_budget: int,
    detect_boundary_fn: Callable[..., tuple[str, list[str]]],
) -> tuple[CopilotToolResult, int]:
    """针对单道 Badcase 在受保护的预算内执行 1–3 组 Playground 实测对照。"""
    if remaining_budget <= 0:
        return (
            CopilotToolResult(
                summary=f"本轮对话已达 Playground 实测上限（最多 {MAX_PROBES_PER_TURN} 组），请基于现有实测结果作答",
                data={"error": "probe budget exhausted", "probes_budget": MAX_PROBES_PER_TURN},
                is_error=True,
            ),
            0,
        )

    if run.adapter not in SUPPORTED_PROBE_ADAPTERS:
        return (
            CopilotToolResult(
                summary=f"当前 Run 适配器 `{run.adapter}` 为离线导入模式，不支持在线 Playground 实测",
                data={"error": "unsupported adapter for probe", "adapter": run.adapter},
                is_error=True,
            ),
            0,
        )

    raw_ref = str(args.get("item_id_or_key") or "").strip()
    if not raw_ref:
        return (
            CopilotToolResult(
                summary="缺少 item_id_or_key 参数",
                data={"error": "missing item_id_or_key"},
                is_error=True,
            ),
            0,
        )

    raw_variants = args.get("variants")
    if not isinstance(raw_variants, list) or not raw_variants:
        return (
            CopilotToolResult(
                summary="variants 不能为空，至少需提供 1 组对比参数",
                data={"error": "variants required"},
                is_error=True,
            ),
            0,
        )

    qa_item = await _resolve_case_item(session, run=run, item_id_or_key=raw_ref)
    if qa_item is None:
        return (
            CopilotToolResult(
                summary=f"未在当前 Run 中找到样本 {raw_ref}",
                data={"error": "case not found"},
                is_error=True,
            ),
            0,
        )

    ret_cfg = dict(run.retrieval_config or {})
    snap = dict(run.config_snapshot or {})
    tuning = dict(snap.get("tuning") or {})

    target_id = _parse_uuid(ret_cfg.get("target_id") or snap.get("target_id"))
    if run.adapter == "http_target" and target_id is None:
        return (
            CopilotToolResult(
                summary="该 http_target Run 缺少 target_id 快照，无法执行在线 Playground 试跑",
                data={"error": "missing target_id"},
                is_error=True,
            ),
            0,
        )

    datasource_id = _parse_uuid(ret_cfg.get("datasource_id") or snap.get("datasource_id"))
    if run.adapter == "knowledge_base" and datasource_id is None:
        return (
            CopilotToolResult(
                summary="该 knowledge_base Run 缺少 datasource_id 快照，无法执行 Playground 试跑",
                data={"error": "missing datasource_id"},
                is_error=True,
            ),
            0,
        )

    parent_results = await eval_repo.results_for_item(
        session, run_id=run.id, dataset_item_id=qa_item.id
    )
    all_results = await eval_repo.results_for_run(session, run.id)
    boundary, _ = detect_boundary_fn(run, all_results)
    is_blackbox = boundary == "blackbox_only"

    baseline_scores: dict[str, float] = {
        row.metric_name: round(float(row.score), 4)
        for row in parent_results
        if row.status == "evaluated" and row.score is not None
    }
    base_trace_id = next((r.trace_id for r in parent_results if r.trace_id is not None), None)
    base_trace = await trace_repo.get_trace(session, base_trace_id) if base_trace_id else None

    exec_mode: ExecutionMode = "retrieve" if run.execution_mode == "retrieve" else "query"
    adapter_name: PlaygroundAdapter = (
        run.adapter  # type: ignore[assignment]
        if run.adapter in SUPPORTED_PROBE_ADAPTERS
        else "mock"
    )
    eval_judge_metrics = [
        row.metric_name
        for row in parent_results
        if row.metric_name in JUDGE_METRICS and row.status != "skipped"
    ]
    if not eval_judge_metrics:
        eval_judge_metrics = (
            ["answer_correctness", "answer_relevancy"]
            if is_blackbox
            else ["answer_correctness", "faithfulness", "answer_relevancy"]
        )
    dedup_judge_metrics = list(dict.fromkeys(eval_judge_metrics))

    max_allowed = min(MAX_VARIANTS_PER_CALL, remaining_budget)
    variants_to_run = [v for v in raw_variants if isinstance(v, dict)][:max_allowed]
    if not variants_to_run:
        return (
            CopilotToolResult(
                summary="variants 格式非法，需为参数对象列表",
                data={"error": "invalid variants"},
                is_error=True,
            ),
            0,
        )

    base_top_k = _safe_int(tuning.get("top_k") or ret_cfg.get("top_k"), default=5, low=1, high=50)
    raw_ret_mode = str(tuning.get("retrieval_mode") or ret_cfg.get("retrieval_mode") or "hybrid")
    base_ret_mode: RetrievalMode = (
        raw_ret_mode  # type: ignore[assignment]
        if raw_ret_mode in ("hybrid", "vector", "keyword")
        else "hybrid"
    )
    base_alpha = _safe_float(
        tuning.get("hybrid_alpha")
        if tuning.get("hybrid_alpha") is not None
        else ret_cfg.get("hybrid_alpha"),
        default=0.6,
        low=0.0,
        high=1.0,
    )
    base_threshold = _safe_float(
        tuning.get("score_threshold")
        if tuning.get("score_threshold") is not None
        else ret_cfg.get("score_threshold"),
        default=0.0,
        low=0.0,
        high=1.0,
    )
    raw_syn = str(tuning.get("synthesis_mode") or ret_cfg.get("synthesis_mode") or "extractive")
    base_syn: SynthesisMode = "llm" if raw_syn == "llm" else "extractive"
    base_temp = _safe_float(
        tuning.get("temperature")
        if tuning.get("temperature") is not None
        else ret_cfg.get("temperature"),
        default=0.1,
        low=0.0,
        high=1.0,
    )
    raw_tpl = str(
        tuning.get("prompt_template") or ret_cfg.get("prompt_template") or "strict_grounded"
    )
    base_tpl: PromptTemplate = (
        raw_tpl  # type: ignore[assignment]
        if raw_tpl in ("strict_grounded", "concise_cs", "custom")
        else "strict_grounded"
    )
    base_sys_prompt = tuning.get("system_prompt") or ret_cfg.get("system_prompt")

    raw_prec = str(tuning.get("precision_mode") or ret_cfg.get("precision_mode") or "at_k")
    base_prec: PrecisionMode = "ap" if raw_prec == "ap" else "at_k"
    raw_match = str(
        tuning.get("evidence_match_mode") or ret_cfg.get("evidence_match_mode") or "exact"
    )
    base_match: EvidenceMatchMode = (
        raw_match  # type: ignore[assignment]
        if raw_match in ("exact", "substring", "token_f1")
        else "exact"
    )

    variants_out: list[dict[str, Any]] = []
    any_ignored_internal = False

    for idx, var in enumerate(variants_to_run, start=1):
        label = _clip(str(var.get("label") or f"实验组 {idx}"), 60) or f"实验组 {idx}"
        changed_params, ignored_internal = _extract_changed_params(var, is_blackbox=is_blackbox)
        if ignored_internal:
            any_ignored_internal = True

        req_top_k = _safe_int(changed_params.get("top_k"), default=base_top_k, low=1, high=50)
        req_ret_mode = (
            changed_params["retrieval_mode"]
            if changed_params.get("retrieval_mode") in ("hybrid", "vector", "keyword")
            else base_ret_mode
        )
        req_alpha = _safe_float(
            changed_params.get("hybrid_alpha"), default=base_alpha, low=0.0, high=1.0
        )
        req_threshold = _safe_float(
            changed_params.get("score_threshold"), default=base_threshold, low=0.0, high=1.0
        )
        req_syn = (
            changed_params["synthesis_mode"]
            if changed_params.get("synthesis_mode") in ("extractive", "llm")
            else base_syn
        )
        req_temp = _safe_float(
            changed_params.get("temperature"), default=base_temp, low=0.0, high=1.0
        )
        req_sys_prompt = (
            str(changed_params["system_prompt"]).strip()[:2000]
            if changed_params.get("system_prompt")
            else base_sys_prompt
        )
        req_tpl = (
            changed_params["prompt_template"]
            if changed_params.get("prompt_template") in ("strict_grounded", "concise_cs", "custom")
            else ("custom" if changed_params.get("system_prompt") else base_tpl)
        )

        try:
            pg_req = RagPlaygroundRequest(
                query=qa_item.query,
                adapter=adapter_name,
                target_id=target_id,
                datasource_id=datasource_id,
                execution_mode=exec_mode,
                top_k=req_top_k,
                retrieval_mode=req_ret_mode,
                hybrid_alpha=req_alpha,
                score_threshold=req_threshold,
                synthesis_mode=req_syn,
                temperature=req_temp,
                prompt_template=req_tpl,
                system_prompt=req_sys_prompt,
                precision_mode=base_prec,
                evidence_match_mode=base_match,
                include_retrieval_metrics=not is_blackbox or exec_mode == "retrieve",
                run_judge=exec_mode == "query",
                judge_metrics=dedup_judge_metrics,
                dataset_item_id=qa_item.id,
            )
            async with session.begin_nested():
                pg_resp = await asyncio.wait_for(
                    rag_playground_service.run_playground(session, user=user, payload=pg_req),
                    timeout=PER_VARIANT_TIMEOUT_SECONDS,
                )
        except TimeoutError:
            variants_out.append(
                {
                    "label": label,
                    "params": changed_params,
                    "status": "error",
                    "error": f"试跑超时（>{int(PER_VARIANT_TIMEOUT_SECONDS)}s）",
                    "scores": {},
                    "deltas": {},
                }
            )
            continue
        except Exception as exc:  # noqa: BLE001
            logger.warning("copilot playground probe variant failed label={} err={}", label, exc)
            variants_out.append(
                {
                    "label": label,
                    "params": changed_params,
                    "status": "error",
                    "error": _clip(str(exc), 180) or "试跑失败",
                    "scores": {},
                    "deltas": {},
                }
            )
            continue

        var_scores = {
            m_name: round(float(m_item.score), 4)
            for m_name, m_item in pg_resp.metrics.items()
            if m_item.status == "evaluated" and m_item.score is not None
        }
        deltas = {
            m_name: round(var_scores[m_name] - baseline_scores[m_name], 4)
            for m_name in var_scores
            if m_name in baseline_scores
        }
        variants_out.append(
            {
                "label": label,
                "params": changed_params,
                "status": "ok" if pg_resp.execution_status == "success" else "error",
                "error": pg_resp.error_message,
                "trace_id": str(pg_resp.trace_id),
                "scores": var_scores,
                "deltas": deltas,
                "answer_preview": _clip(pg_resp.answer, 240),
                "context_count": len(pg_resp.retrieved_contexts),
                "symptom_tag": pg_resp.symptom_tag,
                "auto_root_cause": pg_resp.auto_root_cause,
                "latency_ms": pg_resp.total_latency_ms or pg_resp.latency_ms,
            }
        )

    primary_metric = _pick_primary_metric(baseline_scores, variants_out)
    for var in variants_out:
        p_val = (var.get("scores") or {}).get(primary_metric)
        base_p = baseline_scores.get(primary_metric)
        var["primary_delta"] = (
            round(float(p_val) - float(base_p), 4)
            if isinstance(p_val, (int, float)) and isinstance(base_p, (int, float))
            else None
        )

    succeeded = [
        v
        for v in variants_out
        if v.get("status") == "ok"
        and isinstance((v.get("scores") or {}).get(primary_metric), (int, float))
    ]
    winner_label: str | None = None
    if succeeded:
        winner = max(
            succeeded,
            key=lambda v: (
                float(v["scores"][primary_metric]),
                float(v.get("primary_delta") or 0.0),
                -int(v.get("latency_ms") or 0),
            ),
        )
        winner_label = str(winner["label"])

    consumed = len(variants_to_run)
    probes_used_after = (MAX_PROBES_PER_TURN - remaining_budget) + consumed
    boundary_note = (
        "黑盒模式下已忽略检索内部参数（retrieval_mode/alpha/threshold），仅试跑外部可见参数" if any_ignored_internal else None
    )

    probe_report: dict[str, Any] = {
        "run_id": str(run.id),
        "item_id": str(qa_item.id),
        "item_key": qa_item.item_key,
        "query": _clip(qa_item.query, 240),
        "adapter": run.adapter,
        "execution_mode": exec_mode,
        "epistemic_boundary": boundary,
        "boundary_note": boundary_note,
        "primary_metric": primary_metric,
        "winner_label": winner_label,
        "probes_used": probes_used_after,
        "probes_budget": MAX_PROBES_PER_TURN,
        "playground_url": f"/rag-evaluations/playground?run_id={run.id}&item_id={qa_item.id}",
        "baseline": {
            "scores": baseline_scores,
            "answer_preview": _clip(base_trace.answer if base_trace else "", 240),
            "trace_id": str(base_trace_id) if base_trace_id else None,
        },
        "variants": variants_out,
    }

    winner_suffix = f"，推荐「{winner_label}」" if winner_label else ""
    summary = (
        f"已完成 {qa_item.item_key} 的 {consumed} 组 Playground 实测（主指标 {primary_metric}{winner_suffix}）"
    )
    citation = {
        "kind": "rag_case",
        "id": str(qa_item.id),
        "label": f"{qa_item.item_key} · 实测 {consumed} 组",
        "meta": {"run_id": str(run.id), "item_key": qa_item.item_key},
    }
    return (
        CopilotToolResult(
            summary=summary,
            data={"probe_report": probe_report},
            citations=(citation,),
            probe_report=probe_report,
        ),
        consumed,
    )


__all__ = [
    "MAX_PROBES_PER_TURN",
    "MAX_VARIANTS_PER_CALL",
    "SUPPORTED_PROBE_ADAPTERS",
    "execute_playground_probe",
]
