"""单题 Playground 即时重跑与诊断服务。

职责：
- 复用既有 RAGAdapter 与 ``execute_query`` 同步执行单次检索或问答并落 ``rag_traces``；
- 若关联 ``dataset_item_id``，校验归属并作为默认金标/断言回落，允许调用方显式覆盖调参与金标；
- 复用 ``evaluate_retrieval``、``judge_trace`` 与 ``blackbox_rules`` 计算指标、结论边界、症状与灰盒根因，不创建批量 Run 行。
"""
from __future__ import annotations

import time
import uuid
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.blackbox_rules import (
    METRIC_ASSERTION_PASS,
    build_epistemic_boundary,
    classify_blackbox_symptom,
    classify_graybox_root_cause,
    evaluate_assertions,
)
from app.application.metrics import EvidenceRef, RetrievedItem, evaluate_retrieval
from app.core.config import settings
from app.core.tracing import get_default_span_recorder, trace_scope
from app.models import QaDatasetItem, RagTrace, User
from app.ports.rag import RAGPort
from app.schemas.rag import RagContextRead
from app.schemas.rag_evaluation import (
    DEFAULT_RETRIEVAL_METRICS,
    RagPlaygroundMetricItem,
    RagPlaygroundRequest,
    RagPlaygroundResponse,
)
from app.services import rag_evaluation_service as eval_service
from app.services import rag_target_service
from app.services.rag import build_adapter
from app.services.rag import execute as rag_execute
from app.services.rag_judge_service import judge_trace


def _retrieved_items(trace: RagTrace) -> list[RetrievedItem]:
    items: list[RetrievedItem] = []
    for index, item in enumerate(trace.retrieved_contexts or [], start=1):
        items.append(
            RetrievedItem(
                content=str(item.get("content") or ""),
                document_id=item.get("document_id"),
                chunk_id=item.get("chunk_id"),
                rank=item.get("rank") or index,
            )
        )
    return items


def _gold_evidence_refs(entries: list[dict[str, Any]]) -> list[EvidenceRef]:
    return [
        EvidenceRef(
            document_id=entry.get("document_id"),
            chunk_id=entry.get("chunk_id"),
            text=entry.get("evidence_text"),
        )
        for entry in entries
    ]


def _context_reads(trace: RagTrace) -> list[RagContextRead]:
    return [
        RagContextRead(
            document_id=item.get("document_id"),
            chunk_id=item.get("chunk_id"),
            title=item.get("title"),
            content=str(item.get("content") or ""),
            score=item.get("score"),
            rank=item.get("rank"),
            metadata=dict(item.get("metadata") or {}),
        )
        for item in (trace.retrieved_contexts or [])
    ]


def _evaluated_score(metric: RagPlaygroundMetricItem | None) -> float | None:
    if metric is None:
        return None
    if metric.status == "evaluated" and metric.score is not None:
        return float(metric.score)
    return None


async def run_playground(
    session: AsyncSession,
    *,
    user: User,
    payload: RagPlaygroundRequest,
) -> RagPlaygroundResponse:
    """同步执行单题检索/问答并即时返回指标、结论边界与归因诊断。"""
    started = time.perf_counter()

    source_item: QaDatasetItem | None = None
    if payload.dataset_item_id is not None:
        source_item = await rag_execute.load_item_for_user(
            session, user=user, dataset_item_id=payload.dataset_item_id
        )

    effective_gold_answer: str | None = (
        payload.gold_answer
        if "gold_answer" in payload.model_fields_set
        else (source_item.gold_answer if source_item is not None else None)
    )
    if "gold_evidence" in payload.model_fields_set and payload.gold_evidence is not None:
        effective_gold_evidence = [entry.model_dump() for entry in payload.gold_evidence]
    elif source_item is not None:
        effective_gold_evidence = [dict(entry) for entry in (source_item.gold_evidence or [])]
    else:
        effective_gold_evidence = []

    base_meta = dict(source_item.item_metadata or {}) if source_item is not None else {}
    effective_expected_behavior = (
        payload.expected_behavior
        if "expected_behavior" in payload.model_fields_set and payload.expected_behavior is not None
        else str(base_meta.get("expected_behavior") or "answer")
    )
    effective_assertions = (
        payload.assertions
        if "assertions" in payload.model_fields_set
        else base_meta.get("assertions")
    )

    ephemeral_item = QaDatasetItem(
        version_id=source_item.version_id if source_item is not None else uuid.uuid4(),
        item_key=source_item.item_key if source_item is not None else "PLAYGROUND",
        query=payload.query,
        gold_answer=effective_gold_answer,
        gold_evidence=effective_gold_evidence,
        item_metadata={
            **base_meta,
            "expected_behavior": effective_expected_behavior,
            **({"assertions": effective_assertions} if effective_assertions else {}),
        },
    )

    retrieval_config = eval_service.build_retrieval_config(
        adapter=payload.adapter,
        top_k=payload.top_k,
        precision_mode=payload.precision_mode,
        split="test",
        datasource_id=payload.datasource_id,
        evidence_match_mode=payload.evidence_match_mode,
        retrieval_mode=payload.retrieval_mode,
        hybrid_alpha=payload.hybrid_alpha,
        score_threshold=payload.score_threshold,
        synthesis_mode=payload.synthesis_mode,
        temperature=payload.temperature,
        prompt_template=payload.prompt_template,
        system_prompt=payload.system_prompt,
    )

    adapter: RAGPort
    if payload.adapter == "http_target":
        assert payload.target_id is not None
        target = await rag_target_service.get_target(
            session, user=user, target_id=payload.target_id
        )
        adapter = rag_target_service.build_adapter_for_target(target)
        retrieval_config["target_id"] = str(target.id)
    else:
        adapter = build_adapter(payload.adapter)

    try:
        trace = await rag_execute.execute_query(
            session,
            user=user,
            adapter=adapter,
            query=payload.query,
            mode=payload.execution_mode,
            dataset_item_id=payload.dataset_item_id,
            config=retrieval_config,
        )
    finally:
        await adapter.aclose()

    metrics_out: dict[str, RagPlaygroundMetricItem] = {}
    context_count = len(trace.retrieved_contexts or [])

    if trace.status == "success":
        need_retrieval = payload.execution_mode == "retrieve" or payload.include_retrieval_metrics
        if need_retrieval:
            precision_metric = (
                "context_precision_ap_at_k"
                if payload.precision_mode == "ap"
                else "context_precision_at_k"
            )
            retrieval_metric_names = [
                *(m for m in DEFAULT_RETRIEVAL_METRICS if not m.startswith("context_precision")),
                precision_metric,
            ]
            contexts_missing = (
                payload.adapter == "http_target"
                and trace.context_source == "none"
                and not trace.retrieved_contexts
            )
            if contexts_missing:
                for metric in retrieval_metric_names:
                    metrics_out[metric] = RagPlaygroundMetricItem(
                        metric_name=metric,
                        metric_version=eval_service.metric_version_for(metric),
                        status="skipped",
                        score=None,
                        skipped_reason="blackbox_no_contexts",
                        details={"reason": "blackbox_no_contexts"},
                    )
            else:
                outcome = evaluate_retrieval(
                    _retrieved_items(trace),
                    _gold_evidence_refs(effective_gold_evidence),
                    k=payload.top_k,
                    precision_mode=payload.precision_mode,
                    match_mode=payload.evidence_match_mode,
                )
                for metric in retrieval_metric_names:
                    res = outcome.get(metric)
                    if res is None:
                        continue
                    metrics_out[metric] = RagPlaygroundMetricItem(
                        metric_name=metric,
                        metric_version=eval_service.metric_version_for(metric),
                        status=res.status,
                        score=res.value,
                        skipped_reason=res.skipped_reason,
                        details=dict(res.details or {}),
                    )

        if payload.execution_mode == "query" and payload.run_judge and payload.judge_metrics:
            with trace_scope(trace_id=trace.id, rag_trace_id=trace.id, user_id=user.id):
                judge_outcomes = await judge_trace(
                    session,
                    trace=trace,
                    item=ephemeral_item,
                    metrics=list(payload.judge_metrics),  # type: ignore[arg-type]
                    prompt_version=settings.RAG_JUDGE_PROMPT_VERSION,
                )
            for judge in judge_outcomes:
                metrics_out[judge.metric_name] = RagPlaygroundMetricItem(
                    metric_name=judge.metric_name,
                    metric_version=judge.metric_version,
                    status=judge.status,
                    score=judge.score,
                    skipped_reason=judge.skipped_reason,
                    invalid_reason=judge.invalid_reason,
                    details=dict(judge.details or {}),
                    latency_ms=judge.latency_ms,
                    error_message=judge.error_message,
                )

        if payload.execution_mode == "query" and effective_assertions:
            assertion = evaluate_assertions(trace.answer, effective_assertions)
            metrics_out[METRIC_ASSERTION_PASS] = RagPlaygroundMetricItem(
                metric_name=METRIC_ASSERTION_PASS,
                metric_version="v1",
                status=assertion.status,
                score=assertion.score,
                skipped_reason=assertion.skipped_reason,
                details=dict(assertion.details or {}),
                latency_ms=0,
            )

    recorder = get_default_span_recorder()
    if recorder is not None:
        try:
            await recorder.flush()
        except Exception as rec_exc:  # noqa: BLE001
            logger.warning("playground span flush failed trace={} err={}", trace.id, rec_exc)

    epistemic_boundary = build_epistemic_boundary(
        execution_mode=payload.execution_mode,
        adapter=trace.adapter,
        context_present_items=1 if context_count > 0 else 0,
        total_items=1,
    )

    symptom_tag: str | None = None
    auto_root_cause: str | None = None
    if trace.status == "success" and payload.execution_mode == "query":
        corr = metrics_out.get("answer_correctness")
        rel = metrics_out.get("answer_relevancy")
        faith = metrics_out.get("faithfulness")
        hit = metrics_out.get("hit_rate")
        recall = metrics_out.get("context_recall")
        assertion_row = metrics_out.get(METRIC_ASSERTION_PASS)
        corr_score = _evaluated_score(corr)
        rel_score = _evaluated_score(rel)
        faith_score = _evaluated_score(faith)
        hit_score = _evaluated_score(hit)
        recall_score = _evaluated_score(recall)

        symptom_tag = classify_blackbox_symptom(
            expected_behavior=effective_expected_behavior,
            assertion_details=assertion_row.details if assertion_row else None,
            correctness_score=corr_score,
            relevancy_score=rel_score,
            correctness_details=corr.details if corr else None,
            answer=trace.answer,
        )
        if context_count > 0:
            auto_root_cause = classify_graybox_root_cause(
                hit_rate_score=hit_score,
                context_recall_score=recall_score,
                faithfulness_score=faith_score,
                correctness_score=corr_score,
                correctness_details=corr.details if corr else None,
                faithfulness_details=faith.details if faith else None,
                retrieved_contexts_count=context_count,
            )

    total_latency_ms = int((time.perf_counter() - started) * 1000)
    return RagPlaygroundResponse(
        trace_id=trace.id,
        dataset_item_id=trace.dataset_item_id,
        adapter=trace.adapter,
        execution_mode=payload.execution_mode,
        context_source=trace.context_source,
        context_available=bool(trace.retrieved_contexts),
        execution_status=trace.status,
        error_message=trace.error_message,
        query=trace.query,
        answer=trace.answer,
        retrieved_contexts=_context_reads(trace),
        metrics=metrics_out,
        epistemic_boundary=epistemic_boundary,
        symptom_tag=symptom_tag,
        auto_root_cause=auto_root_cause,
        latency_ms=trace.latency_ms,
        total_latency_ms=total_latency_ms,
    )


__all__ = ["run_playground"]
