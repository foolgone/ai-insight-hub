"""RAG 批量评测执行器（Phase 3C）。

职责：advisory lock → 读取 Run → 逐条执行/复用 Trace → 计算指标 → 写结果 → 聚合。
约束：Run 内串行；每条样本一个 savepoint + 独立 commit；时间预算耗尽时停止领取新样本。
"""
from __future__ import annotations

from decimal import Decimal
import time
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.blackbox_rules import (
    METRIC_ASSERTION_PASS,
    evaluate_assertions,
    merge_assertions,
)
from app.application.metrics import (
    MetricResult,
    EvidenceRef,
    evaluate_retrieval,
    normalize_text,
)
from app.core.advisory_lock import AdvisoryLock
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.tracing import (
    SpanData,
    get_default_span_recorder,
    new_span_id,
    now_utc_naive,
    trace_scope,
)
from app.models import QaDatasetItem, RagEvaluationResult, RagEvaluationRun, RagTrace, Task, User
from app.ports.rag import RAGPort
from app.repositories import qa_dataset as qa_repo
from app.repositories import rag_evaluation as repo
from app.repositories import rag_target as target_repo
from app.repositories import rag_trace as trace_repo
from app.services import rag_evaluation_service as service
from app.services import rag_target_service
from app.services.rag import build_adapter
from app.services.rag import execute as rag_execute
from app.services.rag_judge import judge_trace
from app.services.rag_judge.models import retrieved_items_from_trace as _retrieved_items
from app.application import task_control

STOP_TIME_BUDGET = service.STOP_TIME_BUDGET


class _ByoNoopAdapter:
    """BYO-Traces 离线导入只读占位适配器（不发起外部请求）。"""

    name = "byo_trace"

    async def query(self, query: str, *, config: Mapping[str, Any] | None = None) -> Any:
        del query, config
        raise RuntimeError("byo_trace 适配器禁止发起在线请求")

    async def retrieve(self, query: str, *, config: Mapping[str, Any] | None = None) -> Any:
        del query, config
        raise RuntimeError("byo_trace 适配器禁止发起在线请求")

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


def _trace_contexts(trace: RagTrace) -> list[str]:
    contexts: list[str] = []
    for item in trace.retrieved_contexts or []:
        content = str(item.get("content") or "").strip()
        if content:
            contexts.append(content)
    return contexts


def _gold_evidence(item: QaDatasetItem) -> list[EvidenceRef]:
    refs: list[EvidenceRef] = []
    for entry in item.gold_evidence or []:
        refs.append(
            EvidenceRef(
                document_id=entry.get("document_id"),
                chunk_id=entry.get("chunk_id"),
                text=entry.get("evidence_text"),
            )
        )
    return refs


def _trace_reusable(trace: RagTrace, run: RagEvaluationRun, item: QaDatasetItem) -> bool:
    """复用父 Run 的成功 Trace：配置指纹必须完全相等。

    ``run.retrieval_config`` 在创建时快照 top_k/precision_mode/split（WeKnora 另含
    knowledge_base_id/agent_id/tenant_id）；执行时把它写到 trace 的 ``_request_config``。
    这里逐字比较，避免拿适配器回显（match_count 等）误判。
    """
    if trace.status != "success":
        return False
    if trace.adapter != run.adapter or trace.mode != run.execution_mode:
        return False
    if trace.dataset_item_id != item.id:
        return False
    recorded = dict(trace.retrieval_config or {}).get("_request_config")
    if not isinstance(recorded, dict):
        return False
    return dict(recorded) == dict(run.retrieval_config or {})


def _stamp_request_config(trace: RagTrace, run: RagEvaluationRun) -> None:
    config = dict(trace.retrieval_config or {})
    if "_request_config" in config:
        return
    config["_request_config"] = dict(run.retrieval_config or {})
    trace.retrieval_config = config


async def _resolve_trace(
    session: AsyncSession,
    *,
    run: RagEvaluationRun,
    item: QaDatasetItem,
    adapter: Any,
    user: User,
) -> tuple[RagTrace, bool]:
    if run.parent_run_id is not None and run.retry_scope == "failed_only":
        parent_key = f"rag_eval:{run.parent_run_id}:{item.id}"
        parent_trace = await trace_repo.get_by_idempotency_key(session, parent_key)
        if parent_trace is not None and _trace_reusable(parent_trace, run, item):
            return parent_trace, True

    key = f"rag_eval:{run.id}:{item.id}"
    existing = await trace_repo.get_by_idempotency_key(session, key)
    if existing is not None:
        _stamp_request_config(existing, run)
        await session.flush()
        return existing, False
    if run.adapter == "byo_trace":
        raise ValueError(f"byo_trace_missing: {key}")

    trace = await rag_execute.execute_query(
        session,
        user=user,
        adapter=adapter,
        query=item.query,
        mode=run.execution_mode,  # type: ignore[arg-type]
        dataset_item_id=item.id,
        config=run.retrieval_config,
        task_id=run.task_id,
        idempotency_key=key,
    )
    _stamp_request_config(trace, run)
    await session.flush()
    return trace, False


def _evidence_verified(
    claims: Sequence[Mapping[str, Any]], contexts: Sequence[str]
) -> dict[str, int]:
    normalized = [text for text in (normalize_text(ctx) for ctx in contexts) if text]
    verified = 0
    for claim in claims:
        for evidence in claim.get("evidence") or []:
            candidate = normalize_text(str(evidence))
            if candidate and any(candidate in ctx for ctx in normalized):
                verified += 1
                break
    return {"claims": len(claims), "verified": verified}


def _row_from_metric(
    *,
    run: RagEvaluationRun,
    item: QaDatasetItem,
    trace: RagTrace,
    metric: str,
    result: MetricResult,
    trace_reused: bool,
) -> RagEvaluationResult:
    details = dict(result.details or {})
    details["trace_reused"] = trace_reused
    if trace_reused:
        details["source_trace_id"] = str(trace.id)
    return RagEvaluationResult(
        run_id=run.id,
        dataset_item_id=item.id,
        trace_id=trace.id,
        metric_name=metric,
        metric_version=service.metric_version_for(metric, service.judge_prompt_version_of(run)),
        status=result.status,
        score=result.value,
        skipped_reason=result.skipped_reason,
        details=details,
        judge_config={},
        latency_ms=None,
    )


def _failed_row(
    *,
    run: RagEvaluationRun,
    item: QaDatasetItem,
    metric: str,
    error: str,
    trace_id: uuid.UUID | None = None,
    trace_reused: bool = False,
) -> RagEvaluationResult:
    return RagEvaluationResult(
        run_id=run.id,
        dataset_item_id=item.id,
        trace_id=trace_id,
        metric_name=metric,
        metric_version=service.metric_version_for(metric, service.judge_prompt_version_of(run)),
        status="failed",
        score=None,
        details={"error": error[:1000], "trace_reused": trace_reused},
        judge_config={},
        error_message=error[:2000],
    )


def _copy_parent_result(
    *, run: RagEvaluationRun, item: QaDatasetItem, parent: RagEvaluationResult
) -> RagEvaluationResult:
    details = dict(parent.details or {})
    details["reused_from_run_id"] = str(parent.run_id)
    details["reused_result_id"] = str(parent.id)
    return RagEvaluationResult(
        run_id=run.id,
        dataset_item_id=item.id,
        trace_id=parent.trace_id,
        metric_name=parent.metric_name,
        metric_version=parent.metric_version,
        status=parent.status,
        score=parent.score,
        skipped_reason=parent.skipped_reason,
        invalid_reason=parent.invalid_reason,
        details=details,
        judge_config=dict(parent.judge_config or {}),
        raw_output=parent.raw_output,
        raw_truncated=parent.raw_truncated,
        latency_ms=parent.latency_ms,
        error_message=parent.error_message,
    )


def _strict_row_from_coverage(
    *, run: RagEvaluationRun, item: QaDatasetItem, coverage: RagEvaluationResult
) -> RagEvaluationResult:
    details = dict(coverage.details or {})
    supported = int(details.get("supported_count") or 0)
    unsupported = int(details.get("unsupported_count") or 0)
    insufficient = int(details.get("insufficient_evidence_count") or 0)
    strict_details = {
        "claim_count": details.get("claim_count"),
        "supported_count": supported,
        "unsupported_count": unsupported,
        "insufficient_evidence_count": insufficient,
        "non_factual_count": details.get("non_factual_count"),
        "scorable_claim_count": details.get("scorable_claim_count"),
        "all_insufficient": details.get("all_insufficient"),
        "insufficient_ratio": details.get("insufficient_ratio"),
    }
    status = "skipped"
    score: float | None = None
    skipped_reason: str | None = None
    invalid_reason: str | None = None
    error_message: str | None = None
    if service.is_invalid_result(coverage):
        status = "invalid"
        invalid_reason = coverage.invalid_reason or "contract_violation"
    elif service.is_execution_failed(coverage):
        status = "failed"
        error_message = coverage.error_message
        strict_details["failure_kind"] = (coverage.details or {}).get("failure_kind")
        strict_details["agent_error_type"] = (coverage.details or {}).get("agent_error_type")
    elif coverage.status == "skipped":
        status = "skipped"
        skipped_reason = coverage.skipped_reason
    elif coverage.status == "evaluated":
        if details.get("all_insufficient") or supported + unsupported == 0:
            status = "skipped"
            skipped_reason = "no_decidable_claims"
        else:
            status = "evaluated"
            score = details.get("strict_score")
            if score is None:
                score = round(supported / (supported + unsupported), 6)
            strict_details["strict_score"] = score
            strict_details["strict_gap"] = round(float(coverage.score or 0.0) - float(score), 6)
    return RagEvaluationResult(
        run_id=run.id,
        dataset_item_id=item.id,
        trace_id=coverage.trace_id,
        metric_name=service.FAITHFULNESS_STRICT_METRIC,
        metric_version=coverage.metric_version,
        status=status,
        score=score,
        skipped_reason=skipped_reason,
        invalid_reason=invalid_reason,
        derived_from_result_id=coverage.id,
        details=strict_details,
        judge_config=dict(coverage.judge_config or {}),
        error_message=error_message,
    )


async def _persist_item_rows(
    session: AsyncSession,
    *,
    run: RagEvaluationRun,
    item: QaDatasetItem,
    rows: Sequence[RagEvaluationResult],
    derived_metrics: Sequence[str],
) -> None:
    await repo.add_results_ignore_conflicts(session, rows)
    if service.FAITHFULNESS_STRICT_METRIC not in derived_metrics:
        return
    coverage = await repo.get_result_by_key(
        session,
        run_id=run.id,
        dataset_item_id=item.id,
        metric_name="faithfulness",
        metric_version=service.metric_version_for(
            "faithfulness", service.judge_prompt_version_of(run)
        ),
    )
    if coverage is None:
        logger.warning(
            "rag evaluation strict derive skipped without coverage run={} item={}",
            run.id,
            item.id,
        )
        return
    strict = _strict_row_from_coverage(run=run, item=item, coverage=coverage)
    await repo.add_results_ignore_conflicts(session, [strict])


async def _evaluate_trace(
    session: AsyncSession,
    *,
    run: RagEvaluationRun,
    item: QaDatasetItem,
    trace: RagTrace,
    metrics: Sequence[str],
    judge_metrics: Sequence[str],
    deterministic_metrics: Sequence[str] = (),
    trace_reused: bool,
) -> list[RagEvaluationResult]:
    rows: list[RagEvaluationResult] = []

    if metrics:
        contexts_missing = (
            run.adapter in {"http_target", "byo_trace"}
            and trace.context_source == "none"
            and not trace.retrieved_contexts
        )
        if contexts_missing:
            for metric in metrics:
                rows.append(
                    RagEvaluationResult(
                        run_id=run.id,
                        dataset_item_id=item.id,
                        trace_id=trace.id,
                        metric_name=metric,
                        metric_version=service.metric_version_for(metric),
                        status="skipped",
                        score=None,
                        skipped_reason="blackbox_no_contexts",
                        details={
                            "trace_reused": trace_reused,
                            "reason": "blackbox_no_contexts",
                        },
                        judge_config={},
                    )
                )
        else:
            retrieved = _retrieved_items(trace)
            gold = _gold_evidence(item)
            outcome = evaluate_retrieval(
                retrieved,
                gold,
                k=service.top_k_of(run),
                precision_mode=service.precision_mode_of(run),  # type: ignore[arg-type]
                match_mode=service.evidence_match_mode_of(run),  # type: ignore[arg-type]
            )
            for metric in metrics:
                result = outcome.get(metric)
                if result is None:
                    rows.append(
                        _failed_row(
                            run=run,
                            item=item,
                            metric=metric,
                            error="metric_not_computed",
                            trace_id=trace.id,
                            trace_reused=trace_reused,
                        )
                    )
                else:
                    rows.append(
                        _row_from_metric(
                            run=run,
                            item=item,
                            trace=trace,
                            metric=metric,
                            result=result,
                            trace_reused=trace_reused,
                        )
                    )

    if judge_metrics:
        outcomes = await judge_trace(
            session,
            trace=trace,
            item=item,
            metrics=list(judge_metrics),  # type: ignore[arg-type]
            prompt_version=service.judge_prompt_version_of(run),
            use_cache=service.use_judge_cache_of(run),
        )
        by_metric = {row.metric_name: row for row in outcomes}
        contexts = _trace_contexts(trace)
        for metric in judge_metrics:
            judge = by_metric.get(metric)
            if judge is None:
                rows.append(
                    _failed_row(
                        run=run,
                        item=item,
                        metric=metric,
                        error="metric_not_computed",
                        trace_id=trace.id,
                        trace_reused=trace_reused,
                    )
                )
                continue
            details = dict(judge.details or {})
            details["trace_reused"] = trace_reused
            if trace_reused:
                details["source_trace_id"] = str(trace.id)
            if metric == "faithfulness" and judge.status == "evaluated":
                if "evidence_validation" in details:
                    checks = details.get("evidence_validation") or []
                    details["evidence_verified"] = {
                        "claims": len(details.get("claims") or []),
                        "verified": sum(1 for item in checks if item.get("ok")),
                        "failed": sum(1 for item in checks if not item.get("ok")),
                    }
                else:
                    details["evidence_verified"] = _evidence_verified(
                        details.get("claims") or [], contexts
                    )
            rows.append(
                RagEvaluationResult(
                    run_id=run.id,
                    dataset_item_id=item.id,
                    trace_id=trace.id,
                    metric_name=metric,
                    metric_version=judge.metric_version,
                    status=judge.status,
                    score=judge.score,
                    skipped_reason=judge.skipped_reason,
                    invalid_reason=judge.invalid_reason,
                    details=details,
                    judge_config=dict(judge.judge_config or {}),
                    raw_output=judge.raw_output,
                    raw_truncated=judge.raw_truncated,
                    latency_ms=judge.latency_ms,
                    error_message=judge.error_message,
                )
            )
    if METRIC_ASSERTION_PASS in deterministic_metrics:
        merged_assertions = merge_assertions(
            (item.item_metadata or {}).get("assertions"),
            service.run_assertions_of(run),
        )
        assertion = evaluate_assertions(
            trace.answer,
            merged_assertions,
            latency_ms=trace.latency_ms,
        )
        det_details = dict(assertion.details or {})
        det_details["trace_reused"] = trace_reused
        if trace_reused:
            det_details["source_trace_id"] = str(trace.id)
        rows.append(
            RagEvaluationResult(
                run_id=run.id,
                dataset_item_id=item.id,
                trace_id=trace.id,
                metric_name=METRIC_ASSERTION_PASS,
                metric_version="v1",
                status=assertion.status,
                score=assertion.score,
                skipped_reason=assertion.skipped_reason,
                details=det_details,
                judge_config={},
                latency_ms=0,
            )
        )
    return rows


def _parent_result_reusable(
    parent: RagEvaluationResult, run: RagEvaluationRun, metric: str
) -> bool:
    """父 Run 结果是否可复制：版本一致；Judge 指标还要模型/参数/Prompt SHA 一致。

    skipped 结果不依赖模型，按 metric_version 复用；evaluated 结果必须与当前 Judge
    指纹逐项相等（模型换成 BYOK 或 Prompt 改了都会失配 → 重新执行，安全方向）。
    """
    if parent.status not in ("evaluated", "skipped"):
        return False
    prompt_version = service.judge_prompt_version_of(run)
    if parent.metric_version != service.metric_version_for(metric, prompt_version):
        return False
    if parent.status == "skipped":
        return True
    fingerprints = (run.judge_config or {}).get("metric_fingerprints") or {}
    expected = fingerprints.get(metric)
    if not expected:
        return True  # 检索指标没有 Judge 指纹
    actual = dict(parent.judge_config or {})
    return all(
        actual.get(key) == expected.get(key)
        for key in (
            "model",
            "temperature",
            "max_tokens",
            "prompt_version",
            "resolved_prompt_version",
            "prompt_sha256",
            "schema_version",
            "rubric_version",
            "metric_version",
        )
    )


async def _process_item(
    session: AsyncSession,
    *,
    run: RagEvaluationRun,
    item: QaDatasetItem,
    adapter: Any,
    user: User,
    metrics: Sequence[str],
    judge_metrics: Sequence[str],
    deterministic_metrics: Sequence[str] = (),
    parent_results_by_item: Mapping[uuid.UUID, dict[str, RagEvaluationResult]] | None = None,
) -> None:
    started = time.monotonic()
    expected = service.expected_metrics(run)
    base_expected = [*metrics, *judge_metrics, *deterministic_metrics]
    derived_metrics = [metric for metric in expected if metric not in base_expected]

    parent_results: dict[str, RagEvaluationResult] = {}
    if run.parent_run_id is not None and run.retry_scope == "failed_only":
        if parent_results_by_item is not None:
            parent_results = parent_results_by_item.get(item.id, {})
        else:
            rows = await repo.results_for_item(
                session, run_id=run.parent_run_id, dataset_item_id=item.id
            )
            parent_results = {row.metric_name: row for row in rows}

    to_execute: list[str] = []
    ready: list[RagEvaluationResult] = []
    for metric in base_expected:
        parent = parent_results.get(metric)
        if parent is not None and _parent_result_reusable(parent, run, metric):
            ready.append(_copy_parent_result(run=run, item=item, parent=parent))
        else:
            to_execute.append(metric)

    if to_execute:
        try:
            async with session.begin_nested():
                trace, reused = await _resolve_trace(
                    session, run=run, item=item, adapter=adapter, user=user
                )
                if trace.status != "success":
                    for metric in to_execute:
                        ready.append(
                            _failed_row(
                                run=run,
                                item=item,
                                metric=metric,
                                error=f"trace_failed: {trace.error_message or 'unknown'}",
                                trace_id=trace.id,
                            )
                        )
                else:
                    with trace_scope(rag_trace_id=trace.id):
                        ready.extend(
                            await _evaluate_trace(
                                session,
                                run=run,
                                item=item,
                                trace=trace,
                                metrics=[m for m in to_execute if m in metrics],
                                judge_metrics=[m for m in to_execute if m in judge_metrics],
                                deterministic_metrics=[
                                    m for m in to_execute if m in deterministic_metrics
                                ],
                                trace_reused=reused,
                            )
                        )
                latency = int((time.monotonic() - started) * 1000)
                for row in ready:
                    row.details = {**(row.details or {}), "item_latency_ms": latency}
                await _persist_item_rows(
                    session,
                    run=run,
                    item=item,
                    rows=ready,
                    derived_metrics=derived_metrics,
                )
        except Exception as exc:  # noqa: BLE001 - 单条失败隔离
            logger.opt(exception=exc).warning(
                "rag evaluation item failed run={} item={}", run.id, item.id
            )
            latency = int((time.monotonic() - started) * 1000)
            failed = [
                _failed_row(
                    run=run,
                    item=item,
                    metric=metric,
                    error=f"{type(exc).__name__}: {exc}",
                )
                for metric in base_expected
            ]
            for row in failed:
                row.details = {**(row.details or {}), "item_latency_ms": latency}
            await _persist_item_rows(
                session,
                run=run,
                item=item,
                rows=failed,
                derived_metrics=derived_metrics,
            )
    else:
        latency = int((time.monotonic() - started) * 1000)
        for row in ready:
            row.details = {**(row.details or {}), "item_latency_ms": latency}
        await _persist_item_rows(
            session,
            run=run,
            item=item,
            rows=ready,
            derived_metrics=derived_metrics,
        )


async def _verify_dataset(session: AsyncSession, run: RagEvaluationRun) -> bool:
    version = await qa_repo.get_version(session, run.dataset_version_id)
    if version is None:
        return False
    return (version.checksum or "") == (run.dataset_checksum or "")


async def execute_run(session: AsyncSession, run_id: uuid.UUID) -> dict[str, Any]:
    """在给定 session 上执行（Celery 用 SessionLocal，测试可注入）。"""
    run = await repo.get_run(session, run_id)
    if run is None:
        return {"status": "missing", "run_id": str(run_id)}
    if run.status in service.TERMINAL_RUN_STATUSES:
        return {"status": run.status, "run_id": str(run_id)}

    task = await session.get(Task, run.task_id) if run.task_id else None

    if not await _verify_dataset(session, run):
        run.status = service.RUN_FAILED
        run.error_message = "dataset_modified"
        run.completed_at = service._now_naive()
        if task is not None:
            task.status = "failed"
            task.error_message = "dataset_modified"
            task.completed_at = service._now_naive()
        await session.commit()
        return {"status": run.status, "run_id": str(run_id)}

    run.status = service.RUN_RUNNING
    run.started_at = service._now_naive()
    run.last_heartbeat_at = service._now_naive()
    if task is not None:
        task.status = "running"
        task.started_at = service._now_naive()
        task.current_step = "starting"
    await session.commit()

    user = await session.get(User, run.user_id)
    if user is None:
        run.status = service.RUN_FAILED
        run.error_message = "user_missing"
        await session.commit()
        return {"status": run.status, "run_id": str(run_id)}

    adapter: RAGPort
    try:
        if run.adapter == "http_target":
            if run.target_id is None:
                raise ValueError("http_target 评测缺少 target_id")
            target = await target_repo.get_target(session, run.target_id)
            if target is None:
                raise ValueError(f"target_missing: {run.target_id}")
            adapter = rag_target_service.build_adapter_for_target(target)
        elif run.adapter == "byo_trace":
            adapter = _ByoNoopAdapter()
        else:
            adapter = build_adapter(run.adapter)
    except Exception as exc:  # noqa: BLE001 - 配置错误要落到 Run 上
        run.status = service.RUN_FAILED
        run.error_message = f"adapter_unavailable: {exc}"[:1000]
        run.completed_at = service._now_naive()
        if task is not None:
            task.status = "failed"
            task.error_message = run.error_message
            task.completed_at = service._now_naive()
        await session.commit()
        return {"status": run.status, "run_id": str(run_id)}

    snapshot = run.config_snapshot or {}
    metrics = list(snapshot.get("metrics") or [])
    judge_metrics = list(snapshot.get("judge_metrics") or [])
    deterministic_metrics = list(snapshot.get("deterministic_metrics") or [])
    items = await service.select_items(session, run)
    total = len(items)
    started = time.monotonic()
    stopped_reason: str | None = None
    processed = 0
    root_trace_id = uuid.uuid4()
    root_span_id = new_span_id()
    run_started_at = now_utc_naive()

    parent_results_by_item: dict[uuid.UUID, dict[str, RagEvaluationResult]] | None = None
    if run.parent_run_id is not None and run.retry_scope == "failed_only":
        parent_results_by_item = {}
        for p_row in await repo.results_for_run(session, run.parent_run_id):
            parent_results_by_item.setdefault(p_row.dataset_item_id, {})[p_row.metric_name] = p_row

    try:
        with trace_scope(
            trace_id=root_trace_id,
            span_id=root_span_id,
            task_id=run.task_id,
            user_id=run.user_id,
        ):
            for index, item in enumerate(items, start=1):
                # 外部可能已取消或已被 stale 回收；轻量 2 列查询替代整行 refresh
                live_state = await repo.get_run_status(session, run.id)
                if live_state is None or live_state[0] != service.RUN_RUNNING:
                    await session.refresh(run)
                    stopped_reason = (
                        "stale_worker"
                        if run.status == service.RUN_FAILED and run.error_message == "stale_worker"
                        else service.STOP_CANCELLED
                    )
                    logger.warning(
                        "rag evaluation fenced before item run={} status={} reason={}",
                        run.id,
                        run.status,
                        stopped_reason,
                    )
                    break
                if task is not None and await task_control.is_cancelled(session, task.id):
                    run.status = service.RUN_CANCELLED
                    stopped_reason = service.STOP_CANCELLED
                    break
                if (
                    settings.RAG_EVAL_SOFT_BUDGET_SECONDS > 0
                    and time.monotonic() - started > settings.RAG_EVAL_SOFT_BUDGET_SECONDS
                ):
                    stopped_reason = STOP_TIME_BUDGET
                    logger.warning(
                        "rag evaluation budget exhausted run={} processed={}/{}",
                        run.id,
                        processed,
                        total,
                    )
                    break

                await _process_item(
                    session,
                    run=run,
                    item=item,
                    adapter=adapter,
                    user=user,
                    metrics=metrics,
                    judge_metrics=judge_metrics,
                    deterministic_metrics=deterministic_metrics,
                    parent_results_by_item=parent_results_by_item,
                )
                # 单条执行期间可能被 stale 回收/取消：轻量校验状态，异常时回滚并禁止落库
                live_after = await repo.get_run_status(session, run.id)
                if live_after is None or live_after[0] != service.RUN_RUNNING:
                    await session.rollback()
                    await session.refresh(run)
                    stopped_reason = (
                        "stale_worker"
                        if run.status == service.RUN_FAILED and run.error_message == "stale_worker"
                        else service.STOP_CANCELLED
                    )
                    logger.warning(
                        "rag evaluation fenced after item run={} status={} reason={}",
                        run.id,
                        run.status,
                        stopped_reason,
                    )
                    break
                processed += 1
                run.last_heartbeat_at = service._now_naive()
                if task is not None:
                    task.progress = min(95, 5 + int(processed / total * 90)) if total else 5
                    task.current_step = f"evaluated {processed}/{total}"
                await session.commit()
    finally:
        await adapter.aclose()
        recorder = get_default_span_recorder()
        if recorder is not None:
            try:
                await recorder.record_span(
                    SpanData(
                        trace_id=root_trace_id,
                        span_id=root_span_id,
                        parent_span_id=None,
                        task_id=run.task_id,
                        user_id=run.user_id,
                        span_kind="workflow",
                        name="rag_evaluation.run",
                        agent_name="rag_evaluation",
                        status=(
                            "cancelled"
                            if stopped_reason == service.STOP_CANCELLED
                            else ("error" if run.status == service.RUN_FAILED else "ok")
                        ),
                        started_at=run_started_at,
                        ended_at=now_utc_naive(),
                        duration_ms=max(int((time.monotonic() - started) * 1000), 0),
                        input_tokens=0,
                        output_tokens=0,
                        cost_usd=Decimal("0"),
                        attributes={
                            "rag.run_id": str(run.id),
                            "rag.execution_mode": run.execution_mode,
                            "rag.adapter": run.adapter,
                            "rag.total_items": total,
                            "rag.processed": processed,
                        },
                    )
                )
                await recorder.flush()
            except Exception as rec_exc:  # noqa: BLE001
                logger.warning("rag run root span emit failed run={} err={}", run.id, rec_exc)

    if stopped_reason != service.STOP_CANCELLED:
        # 收尾前再对齐一次：被 stale 回收/其它执行者结束后不得覆盖状态
        await session.refresh(run)
        if run.status not in (service.RUN_RUNNING, service.RUN_CANCELLED):
            logger.warning(
                "rag evaluation skip finalize run={} status={} reason={}",
                run.id,
                run.status,
                run.error_message,
            )
            return {
                "status": run.status,
                "run_id": str(run.id),
                "processed": processed,
                "total": total,
                "stopped_reason": stopped_reason or run.error_message,
            }

    await service.finalize_run(session, run, stopped_reason=stopped_reason)

    if task is not None:
        if run.status == service.RUN_CANCELLED:
            task.status = "cancelled"
        elif run.status == service.RUN_FAILED:
            task.status = "failed"
            task.error_message = run.error_message
        else:
            task.status = "completed"
        task.progress = 100
        task.current_step = run.status
        task.completed_at = service._now_naive()
        task.result = {
            "run_id": str(run.id),
            "status": run.status,
            "total_items": run.total_items,
            "failed_items": run.failed_items,
            "unprocessed_items": max(0, run.total_items - processed),
        }
    await session.commit()

    return {
        "status": run.status,
        "run_id": str(run.id),
        "processed": processed,
        "total": total,
        "stopped_reason": stopped_reason,
    }


async def run_rag_evaluation(run_id: str) -> dict[str, Any]:
    """Celery 入口：获取 Run 级 advisory lock 后执行。"""
    rid = uuid.UUID(run_id)
    lock = AdvisoryLock.for_run(rid)
    if not await lock.acquire():
        logger.info("rag evaluation already locked run={}", rid)
        return {"status": "locked", "run_id": run_id}
    try:
        async with SessionLocal() as session:
            return await execute_run(session, rid)
    finally:
        await lock.release()


__all__ = ["execute_run", "run_rag_evaluation"]
