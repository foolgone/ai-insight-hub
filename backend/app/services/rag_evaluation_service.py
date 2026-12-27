"""RAG 批量评测服务（Phase 3C）：创建、重试、取消、聚合、汇总、stale 回收。

执行循环在 ``rag_evaluation_runner``；本模块只做编排与状态，不调用模型。
"""
from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Mapping, Sequence

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.rag_judge_agent import RagJudgeAgent, RagJudgePromptError, resolve_prompt_version
from app.application.blackbox_rules import (
    METRIC_ASSERTION_PASS,
    build_abstention_stats,
    build_epistemic_boundary,
    build_longitudinal_compare,
    build_probe_breakdown,
    build_remediation_plan,
    classify_blackbox_symptom,
    classify_graybox_root_cause,
)
from app.application.gate_evaluator import evaluate_gate
from app.application.http_target_parser import normalize_contexts
from app.application.metrics import normalize_text
from app.core.advisory_lock import AdvisoryLock
from app.core.config import settings
from app.core.exceptions import (
    RagEvaluationConflictError,
    RagEvaluationInvalidError,
    RagEvaluationNotFoundError,
    RagTargetNotFoundError,
)
from app.core.ownership import assert_owner
from app.core.pagination import PaginationParams
from app.core.time import now_utc_naive as _now_naive
from app.models import (
    DataSource,
    KnowledgeGap,
    QaDatasetItem,
    RagCaseReview,
    RagEvaluationResult,
    RagEvaluationRun,
    RagTrace,
    Task,
    User,
)
from app.repositories import knowledge_gaps as knowledge_gaps_repo
from app.repositories import qa_dataset as qa_repo
from app.repositories import rag_evaluation as repo
from app.repositories import rag_target as target_repo
from app.repositories import rag_trace as trace_repo
from app.schemas.agents.rag_judge import (
    FAITHFULNESS_STRICT_METRIC,
    JUDGE_SCHEMA_V3,
    RAG_JUDGE_METRICS,
    judge_schema_version,
    metric_version_for_prompt,
)
from app.schemas.rag_evaluation import (
    DEFAULT_THRESHOLDS,
    RagBadcaseRerunRequest,
    RagByoImportRequest,
    RagCaseReviewUpsert,
    RagEvaluationCreate,
    RagGateCreateRequest,
    RagPromoteGapRequest,
)

RUN_PENDING = "pending"
RUN_RUNNING = "running"
RUN_COMPLETED = "completed"
RUN_PARTIAL_FAILED = "partial_failed"
RUN_FAILED = "failed"
RUN_CANCELLED = "cancelled"

RETRIEVAL_METRIC_VERSION = "v1"

STOP_TIME_BUDGET = "time_budget_exhausted"
STOP_CANCELLED = "cancelled"

TERMINAL_RUN_STATUSES = (RUN_COMPLETED, RUN_PARTIAL_FAILED, RUN_FAILED, RUN_CANCELLED)

now_naive = _now_naive


def needs_llm_credential(
    *,
    execution_mode: str,
    judge_metrics: Sequence[str] | None = None,
    adapter: str | None = None,
    synthesis_mode: str | None = None,
    run_judge: bool = True,
) -> bool:
    """判定本次 RAG 评测 / 重跑 / Playground 是否真正依赖用户 BYOK LLM 凭据。

    纯检索模式、确定性断言模式或 FAQ 原文拼接模式均 0 LLM 依赖，不拦截。
    """
    if execution_mode != "query":
        return False
    if run_judge and judge_metrics:
        return True
    return adapter == "knowledge_base" and synthesis_mode == "llm"


def needs_llm_credential_for_run(
    run: RagEvaluationRun,
    *,
    synthesis_mode_override: str | None = None,
) -> bool:
    """基于已有 Run 快照判定 Badcase 重跑是否依赖 BYOK LLM 凭据。"""
    snapshot = run.config_snapshot or {}
    judge_cfg = run.judge_config or {}
    judge_metrics = (
        snapshot.get("judge_metrics")
        or list((judge_cfg.get("metric_fingerprints") or {}).keys())
        or []
    )
    effective_synthesis = synthesis_mode_override or (run.retrieval_config or {}).get(
        "synthesis_mode"
    )
    return needs_llm_credential(
        execution_mode=run.execution_mode,
        judge_metrics=judge_metrics,
        adapter=run.adapter,
        synthesis_mode=effective_synthesis,
    )


def metric_version_for(metric_name: str, prompt_version: str | None = None) -> str:
    """指标版本：Judge/派生指标按 Prompt；检索指标始终 v1。"""
    if metric_name in RAG_JUDGE_METRICS or metric_name == FAITHFULNESS_STRICT_METRIC:
        return metric_version_for_prompt(metric_name, prompt_version)
    return RETRIEVAL_METRIC_VERSION


def is_invalid_result(row: RagEvaluationResult) -> bool:
    """A/B invalid 统一识别：status=invalid 或 failed+invalid_reason。"""
    return row.status == "invalid" or (row.status == "failed" and bool(row.invalid_reason))


def is_execution_failed(row: RagEvaluationResult) -> bool:
    """只有 failed 且无 invalid_reason 才是执行失败。"""
    return row.status == "failed" and not row.invalid_reason


def item_bucket(rows: Sequence[RagEvaluationResult]) -> str:
    """Item 状态：failed > invalid > evaluated > skipped（有 row 即非 unprocessed）。"""
    if any(is_execution_failed(row) for row in rows):
        return "failed"
    if any(is_invalid_result(row) for row in rows):
        return "invalid"
    if any(row.status == "evaluated" for row in rows):
        return "evaluated"
    return "skipped"


def judge_prompt_version_of(run: RagEvaluationRun) -> str:
    """Run 的 Judge Prompt 版本；优先 run.judge_config，其次快照；缺失按 v1.0.0。"""
    config = run.judge_config or {}
    snapshot = (run.config_snapshot or {}).get("judge_config") or {}
    return str(config.get("prompt_version") or snapshot.get("prompt_version") or "v1.0.0")


def use_judge_cache_of(run: RagEvaluationRun) -> bool:
    """Run 是否启用 Judge 请求级缓存；历史未写入快照的 Run 默认 True。"""
    snapshot = run.config_snapshot or {}
    if "use_judge_cache" in snapshot:
        return bool(snapshot["use_judge_cache"])
    return True


def run_assertions_of(run: RagEvaluationRun) -> dict[str, Any] | None:
    """返回 Run 级全局确定性断言配置（如有）。"""
    snapshot = run.config_snapshot or {}
    raw = snapshot.get("run_assertions")
    return dict(raw) if isinstance(raw, dict) and raw else None


def build_retrieval_config(
    *,
    adapter: str,
    top_k: int,
    precision_mode: str,
    split: str,
    evidence_match_mode: str = "exact",
    datasource_id: uuid.UUID | None = None,
    category: str | None = None,
    retrieval_mode: str = "hybrid",
    hybrid_alpha: float = 0.6,
    score_threshold: float = 0.0,
    synthesis_mode: str = "extractive",
    temperature: float = 0.1,
    prompt_template: str = "strict_grounded",
    system_prompt: str | None = None,
) -> dict[str, Any]:
    """Run 的检索/生成配置指纹：Trace 复用要求与当前配置**完全相等**。

    默认调参保持既有极简字典结构，非默认参数（如阈值/权重/生成策略）才写入指纹，
    既兼容历史断言，又能精确区分调参实验。
    """
    config: dict[str, Any] = {
        "top_k": top_k,
        "precision_mode": precision_mode,
        "split": split,
    }
    if category:
        config["category"] = category
    if evidence_match_mode != "exact":
        config["evidence_match_mode"] = evidence_match_mode
    if adapter == "knowledge_base":
        if datasource_id is not None:
            config["datasource_id"] = str(datasource_id)
        if retrieval_mode != "hybrid":
            config["retrieval_mode"] = retrieval_mode
        if abs(float(hybrid_alpha) - 0.6) > 1e-6:
            config["hybrid_alpha"] = round(float(hybrid_alpha), 4)
        if float(score_threshold) > 0.0:
            config["score_threshold"] = round(float(score_threshold), 4)
        if synthesis_mode != "extractive":
            config["synthesis_mode"] = synthesis_mode
            config["temperature"] = round(float(temperature), 3)
            config["prompt_template"] = prompt_template
            if prompt_template == "custom" and system_prompt:
                config["system_prompt"] = system_prompt
    if adapter == "weknora":
        config.update(
            {
                "knowledge_base_id": settings.WEKNORA_KB_ID or None,
                "agent_id": settings.WEKNORA_AGENT_ID or None,
                "tenant_id": settings.WEKNORA_TENANT_ID or None,
            }
        )
    if adapter == "http_target":
        config["target_id"] = None
    return config


def build_judge_config(
    judge_metrics: Sequence[str], *, prompt_version: str | None = None
) -> dict[str, Any]:
    """当前 Judge 指纹（模型/温度/max_tokens/Prompt SHA/Schema/指标版本）。

    仅用于新建 Run；retry 必须复制父 Run 快照，不得调用本函数。
    """
    if not judge_metrics:
        return {}
    resolved_prompt_version = resolve_prompt_version(prompt_version)
    fingerprints: dict[str, Any] = {}
    for metric in judge_metrics:
        agent = RagJudgeAgent(
            metric, prompt_version=resolved_prompt_version  # type: ignore[arg-type]
        )
        fingerprints[metric] = {
            "agent": agent.config.name,
            "model": settings.DEFAULT_LLM_MODEL,
            "temperature": agent.config.temperature,
            "max_tokens": agent.config.max_tokens,
            "prompt_version": agent.prompt_version,
            "resolved_prompt_version": agent.prompt_version,
            "prompt_sha256": agent.prompt_sha256,
            "schema_version": agent.schema_version,
            "rubric_version": agent.rubric_version,
            "metric_version": agent.metric_version,
        }
    return {
        "model": settings.DEFAULT_LLM_MODEL,
        "temperature": settings.DEFAULT_TEMPERATURE,
        "prompt_version": resolved_prompt_version,
        "schema_version": next((item["schema_version"] for item in fingerprints.values()), None),
        "rubric_version": next((item["rubric_version"] for item in fingerprints.values()), None),
        "metric_versions": {
            metric: fingerprint["metric_version"] for metric, fingerprint in fingerprints.items()
        },
        "metric_fingerprints": fingerprints,
    }


def expected_metrics(run: RagEvaluationRun) -> list[str]:
    snapshot = run.config_snapshot or {}
    metrics = list(snapshot.get("metrics") or [])
    metrics.extend(snapshot.get("judge_metrics") or [])
    for det_metric in snapshot.get("deterministic_metrics") or []:
        if det_metric not in metrics:
            metrics.append(det_metric)
    derived = list(snapshot.get("derived_metrics") or [])
    if (
        not derived
        and judge_schema_version(judge_prompt_version_of(run)) == JUDGE_SCHEMA_V3
        and "faithfulness" in snapshot.get("judge_metrics", [])
    ):
        derived = [FAITHFULNESS_STRICT_METRIC]
    for metric in derived:
        if metric not in metrics:
            metrics.append(metric)
    return metrics


def precision_mode_of(run: RagEvaluationRun) -> str:
    return str((run.retrieval_config or {}).get("precision_mode") or "at_k")


def evidence_match_mode_of(run: RagEvaluationRun) -> str:
    return str((run.retrieval_config or {}).get("evidence_match_mode") or "exact")


def top_k_of(run: RagEvaluationRun) -> int:
    return int((run.retrieval_config or {}).get("top_k") or 5)


# --------------------------------------------------------------------------- 创建 / 查询


async def _dataset_bundle(
    session: AsyncSession, *, version_id: uuid.UUID, user: User
) -> tuple[Any, Any]:
    version = await qa_repo.get_version(session, version_id)
    if version is None:
        raise RagEvaluationNotFoundError(details={"version_id": str(version_id)})
    dataset = await qa_repo.get_dataset(session, version.dataset_id)
    if dataset is None:
        raise RagEvaluationNotFoundError(details={"dataset_id": str(version.dataset_id)})
    assert_owner(dataset.user_id, user)
    return dataset, version


def _prepare_judge_and_snapshot(
    *,
    dataset: Any,
    version: Any,
    execution_mode: str,
    adapter: str,
    split: str,
    limit: int,
    include_retrieval_metrics: bool,
    metrics: list[str],
    judge_metrics: list[str],
    deterministic_metrics: list[str],
    judge_prompt_version: str | None,
    retrieval_config: dict[str, Any],
    thresholds: dict[str, float] | None,
    use_judge_cache: bool,
    extra_snapshot: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """统一构造 Judge 指纹配置与 Run ``config_snapshot``（被 create_run / import_byo_traces 共用）。"""
    try:
        judge_config = build_judge_config(judge_metrics, prompt_version=judge_prompt_version)
    except RagJudgePromptError as exc:
        raise RagEvaluationInvalidError(
            "指定的 Judge Prompt 不可用",
            details={
                "judge_prompt_version": judge_prompt_version,
                "error": str(exc)[:500],
            },
        ) from exc

    resolved_prompt_version = judge_config.get("prompt_version")
    derived_metrics: list[str] = (
        [FAITHFULNESS_STRICT_METRIC]
        if (
            judge_schema_version(resolved_prompt_version) == JUDGE_SCHEMA_V3
            and "faithfulness" in judge_metrics
        )
        else []
    )
    snapshot: dict[str, Any] = {
        "dataset_id": str(dataset.id),
        "dataset_name": dataset.name,
        "dataset_source_type": dataset.source_type,
        "dataset_version_id": str(version.id),
        "dataset_version": version.version,
        "dataset_checksum": version.checksum,
        "execution_mode": execution_mode,
        "adapter": adapter,
        "split": split,
        "limit": limit,
        "include_retrieval_metrics": include_retrieval_metrics,
        "metrics": metrics,
        "judge_metrics": judge_metrics,
        "deterministic_metrics": deterministic_metrics,
        "derived_metrics": derived_metrics,
        "metric_versions": {
            metric: metric_version_for(metric, resolved_prompt_version)
            for metric in [*metrics, *judge_metrics, *deterministic_metrics, *derived_metrics]
        },
        "retrieval_config": retrieval_config,
        "thresholds": {
            metric: (
                thresholds[metric]
                if thresholds and metric in thresholds
                else DEFAULT_THRESHOLDS[metric]
            )
            for metric in [*metrics, *judge_metrics, *deterministic_metrics]
            if (thresholds and metric in thresholds)
            or (thresholds is None and metric in DEFAULT_THRESHOLDS)
        },
        "judge_config": judge_config,
        "use_judge_cache": use_judge_cache,
        "max_items": settings.RAG_EVAL_MAX_ITEMS,
        **(extra_snapshot or {}),
    }
    return judge_config, snapshot


async def create_run(
    session: AsyncSession,
    *,
    user: User,
    payload: RagEvaluationCreate,
    gate_policy: dict[str, Any] | None = None,
) -> tuple[RagEvaluationRun, Task]:
    dataset, version = await _dataset_bundle(
        session, version_id=payload.dataset_version_id, user=user
    )
    if version.status != "published":
        raise RagEvaluationConflictError(
            "数据集版本未发布，不能创建评测",
            details={"version_id": str(version.id), "status": version.status},
        )

    all_items = await qa_repo.list_all_items(session, version.id)
    if payload.limit > settings.RAG_EVAL_MAX_ITEMS:
        raise RagEvaluationInvalidError(
            "单次评测条目数超过上限",
            details={
                "limit": payload.limit,
                "max_items": settings.RAG_EVAL_MAX_ITEMS,
            },
        )
    if payload.item_ids:
        wanted = set(payload.item_ids)
        missing = wanted - {item.id for item in all_items}
        if missing:
            raise RagEvaluationInvalidError(
                "item_ids 包含不属于该版本的条目",
                details={"missing": [str(item) for item in missing][:10]},
            )
        candidates = [item for item in all_items if item.id in wanted]
    else:
        candidates = [item for item in all_items if item.split == payload.split]
        if payload.category:
            candidates = [
                item for item in candidates if (item.category or "").strip() == payload.category
            ]
    if not candidates:
        raise RagEvaluationInvalidError(
            "当前切片下没有可评测条目" if payload.category else "数据集版本没有可评测条目",
            details={
                "version_id": str(version.id),
                "split": payload.split,
                **({"category": payload.category} if payload.category else {}),
            },
        )

    selected = candidates[: payload.limit]
    metrics = (
        list(payload.metrics or [])
        if payload.execution_mode == "retrieve" or payload.include_retrieval_metrics
        else []
    )
    judge_metrics = list(payload.judge_metrics or []) if payload.execution_mode == "query" else []

    target_snapshot: dict[str, Any] | None = None
    target_id: uuid.UUID | None = None
    if payload.adapter == "http_target":
        if payload.target_id is None:
            raise RagEvaluationInvalidError("http_target 适配器必须提供 target_id")
        target = await target_repo.get_target(session, payload.target_id)
        if target is None:
            raise RagTargetNotFoundError(details={"target_id": str(payload.target_id)})
        assert_owner(target.user_id, user)
        target_id = target.id
        target_snapshot = {
            "target_id": str(target.id),
            "target_name": target.name,
            "env_tag": target.env_tag,
            "preset_type": target.preset_type,
            "detected_capability": target.detected_capability,
            "endpoint_url": target.endpoint_url,
            "response_format": target.response_format,
        }

    retrieval_config = build_retrieval_config(
        adapter=payload.adapter,
        top_k=payload.top_k,
        precision_mode=payload.precision_mode,
        split=payload.split,
        evidence_match_mode=payload.evidence_match_mode,
        datasource_id=payload.datasource_id,
        category=payload.category,
        retrieval_mode=payload.retrieval_mode,
        hybrid_alpha=payload.hybrid_alpha,
        score_threshold=payload.score_threshold,
        synthesis_mode=payload.synthesis_mode,
        temperature=payload.temperature,
        prompt_template=payload.prompt_template,
        system_prompt=payload.system_prompt,
    )
    if target_id is not None and target_snapshot is not None:
        retrieval_config["target_id"] = str(target_id)
        retrieval_config["target_name"] = target_snapshot["target_name"]
    run_assertions_dict = (
        payload.run_assertions.model_dump(exclude_none=True)
        if payload.run_assertions is not None and payload.run_assertions.has_any_rule()
        else None
    )
    deterministic_metrics: list[str] = (
        [METRIC_ASSERTION_PASS]
        if (
            payload.execution_mode == "query"
            and (
                bool(run_assertions_dict)
                or any((item.item_metadata or {}).get("assertions") for item in selected)
            )
        )
        else []
    )
    if (
        payload.execution_mode == "query"
        and not metrics
        and not judge_metrics
        and not deterministic_metrics
    ):
        raise RagEvaluationInvalidError(
            "query 模式至少需要启用检索指标、Judge 指标或规则断言之一（纯确定性模式请配置 run_assertions 或单题断言）"
        )

    extra_snapshot: dict[str, Any] = {
        "category": payload.category,
        "tuning": {
            "top_k": payload.top_k,
            "precision_mode": payload.precision_mode,
            "retrieval_mode": payload.retrieval_mode,
            "hybrid_alpha": payload.hybrid_alpha,
            "score_threshold": payload.score_threshold,
            "synthesis_mode": payload.synthesis_mode,
            "temperature": payload.temperature,
            "prompt_template": payload.prompt_template,
            "category": payload.category,
        },
    }
    if run_assertions_dict is not None:
        extra_snapshot["run_assertions"] = run_assertions_dict
    if gate_policy is not None:
        extra_snapshot["gate_policy"] = gate_policy
    if target_snapshot is not None:
        extra_snapshot["target_snapshot"] = target_snapshot

    judge_config, config_snapshot = _prepare_judge_and_snapshot(
        dataset=dataset,
        version=version,
        execution_mode=payload.execution_mode,
        adapter=payload.adapter,
        split=payload.split,
        limit=payload.limit,
        include_retrieval_metrics=payload.include_retrieval_metrics,
        metrics=metrics,
        judge_metrics=judge_metrics,
        deterministic_metrics=deterministic_metrics,
        judge_prompt_version=payload.judge_prompt_version,
        retrieval_config=retrieval_config,
        thresholds=payload.thresholds,
        use_judge_cache=payload.use_judge_cache,
        extra_snapshot=extra_snapshot,
    )

    run_id = uuid.uuid4()
    task = Task(
        task_type="rag_eval",
        task_name="RAG 批量评测",
        user_id=user.id,
        params={"run_id": str(run_id)},
        status="pending",
        progress=0,
    )
    session.add(task)
    await session.flush()

    run = RagEvaluationRun(
        id=run_id,
        user_id=user.id,
        task_id=task.id,
        attempt=1,
        retry_scope="all",
        dataset_id=dataset.id,
        dataset_name=dataset.name,
        dataset_version_id=version.id,
        dataset_checksum=version.checksum,
        execution_mode=payload.execution_mode,
        adapter=payload.adapter,
        target_id=target_id,
        retrieval_config=retrieval_config,
        judge_config=judge_config,
        config_snapshot=config_snapshot,
        item_selection={
            "mode": "all",
            "split": payload.split,
            "item_ids": [str(item.id) for item in selected],
        },
        total_items=len(selected),
        status=RUN_PENDING,
    )
    await repo.add_run(session, run)
    logger.info(
        "rag evaluation created run={} version={} mode={} items={}",
        run.id,
        version.id,
        payload.execution_mode,
        run.total_items,
    )
    return run, task


async def get_run(session: AsyncSession, *, user: User, run_id: uuid.UUID) -> RagEvaluationRun:
    run = await repo.get_run(session, run_id)
    if run is None:
        raise RagEvaluationNotFoundError(details={"run_id": str(run_id)})
    assert_owner(run.user_id, user)
    return run


async def list_runs(
    session: AsyncSession,
    *,
    user: User,
    dataset_id: uuid.UUID | None,
    dataset_version_id: uuid.UUID | None,
    status: str | None,
    execution_mode: str | None,
    adapter: str | None,
    params: PaginationParams,
) -> tuple[list[RagEvaluationRun], Any]:
    scope = None if user.role == "admin" else user.id
    return await repo.list_runs(
        session,
        user_id=scope,
        dataset_id=dataset_id,
        dataset_version_id=dataset_version_id,
        status=status,
        execution_mode=execution_mode,
        adapter=adapter,
        parent_run_id=None,
        params=params,
    )


async def list_results(
    session: AsyncSession,
    *,
    user: User,
    run_id: uuid.UUID,
    metric_name: str | None,
    status: str | None,
    dataset_item_id: uuid.UUID | None,
    params: PaginationParams,
) -> tuple[list[RagEvaluationResult], Any]:
    await get_run(session, user=user, run_id=run_id)
    return await repo.list_results(
        session,
        run_id=run_id,
        metric_name=metric_name,
        status=status,
        dataset_item_id=dataset_item_id,
        params=params,
    )


# --------------------------------------------------------------------------- 取消 / 重试


async def cancel_run(session: AsyncSession, *, user: User, run_id: uuid.UUID) -> RagEvaluationRun:
    from app.services import task_service

    run = await get_run(session, user=user, run_id=run_id)
    if run.status in TERMINAL_RUN_STATUSES:
        raise RagEvaluationConflictError("评测已结束，无法取消", details={"status": run.status})
    if run.task_id is not None:
        await task_service.cancel(session, user=user, task_id=run.task_id)
    run.status = RUN_CANCELLED
    run.completed_at = _now_naive()
    await session.flush()
    return run


def _assert_parent_snapshot_available(parent: RagEvaluationRun) -> str:
    """校验父 Run 的 Prompt/Schema/指标版本仍可用；不可用则拒绝 retry。"""
    prompt_version = judge_prompt_version_of(parent)
    snapshot = parent.config_snapshot or {}
    judge_metrics = list(snapshot.get("judge_metrics") or [])
    try:
        fingerprints = (parent.judge_config or {}).get("metric_fingerprints") or {}
        for metric in judge_metrics:
            agent = RagJudgeAgent(metric, prompt_version=prompt_version)
            current_sha = agent.prompt_sha256
            expected_sha = (fingerprints.get(metric) or {}).get("prompt_sha256")
            if expected_sha and expected_sha != current_sha:
                raise RagEvaluationConflictError(
                    "父快照 Prompt 内容已变化，必须新建 Run",
                    details={"metric": metric, "prompt_version": prompt_version},
                )
    except RagJudgePromptError as exc:
        raise RagEvaluationConflictError(
            "父快照不可用，必须新建 Run",
            details={"prompt_version": prompt_version, "error": str(exc)[:500]},
        ) from exc

    expected_schema = judge_schema_version(prompt_version)
    snapshot_schema = (parent.judge_config or {}).get("schema_version") or (
        (snapshot.get("judge_config") or {}).get("schema_version")
    )
    if snapshot_schema and snapshot_schema != expected_schema:
        raise RagEvaluationConflictError(
            "父快照 Schema 不可用，必须新建 Run",
            details={"snapshot_schema": snapshot_schema, "expected_schema": expected_schema},
        )

    expected_versions = snapshot.get("metric_versions") or {}
    for metric in judge_metrics:
        current = metric_version_for(metric, prompt_version)
        recorded = expected_versions.get(metric)
        if recorded and recorded != current:
            raise RagEvaluationConflictError(
                "父快照指标版本不可用，必须新建 Run",
                details={
                    "metric": metric,
                    "snapshot_version": recorded,
                    "current_version": current,
                },
            )
    return prompt_version


def retry_candidates(
    *,
    all_ids: set[uuid.UUID],
    expected: Sequence[str],
    expected_versions: dict[str, str],
    state: dict[uuid.UUID, dict[str, RagEvaluationResult]],
) -> list[uuid.UUID]:
    """Item 级重试候选：任一 invalid 排除整个 Item。"""
    candidates: list[uuid.UUID] = []
    for item_id in all_ids:
        rows = state.get(item_id, {})
        if any(is_invalid_result(row) for row in rows.values()):
            continue
        needs_retry = any(
            metric not in rows
            or is_execution_failed(rows[metric])
            or rows[metric].metric_version != expected_versions[metric]
            for metric in expected
        )
        if needs_retry:
            candidates.append(item_id)
    return sorted(candidates, key=str)


async def retry_run(
    session: AsyncSession, *, user: User, run_id: uuid.UUID
) -> tuple[RagEvaluationRun, Task]:
    parent = await get_run(session, user=user, run_id=run_id)
    if parent.status not in (RUN_COMPLETED, RUN_PARTIAL_FAILED, RUN_FAILED, RUN_CANCELLED):
        raise RagEvaluationConflictError("评测尚未结束，不能重试", details={"status": parent.status})
    existing = await repo.list_child_runs(session, parent.id, retry_scope="failed_only")
    if existing:
        raise RagEvaluationConflictError(
            "该评测已存在重试运行",
            details={"child_run_id": str(existing[0].id)},
        )

    all_ids = {uuid.UUID(str(item)) for item in (parent.item_selection or {}).get("item_ids", [])}
    retry_prompt_version = _assert_parent_snapshot_available(parent)
    retry_judge = dict(parent.judge_config or {})
    expected = expected_metrics(parent)
    expected_versions = {
        metric: metric_version_for(metric, retry_prompt_version) for metric in expected
    }
    parent_results = await repo.results_for_run(session, parent.id)
    state: dict[uuid.UUID, dict[str, RagEvaluationResult]] = defaultdict(dict)
    for row in parent_results:
        state[row.dataset_item_id][row.metric_name] = row

    candidates = retry_candidates(
        all_ids=all_ids,
        expected=expected,
        expected_versions=expected_versions,
        state=state,
    )
    if not candidates:
        raise RagEvaluationConflictError("没有失败的样本需要重试", details={"run_id": str(parent.id)})

    new_run_id = uuid.uuid4()
    task = Task(
        task_type="rag_eval",
        task_name="RAG 批量评测（重试失败）",
        user_id=user.id,
        params={"run_id": str(new_run_id)},
        status="pending",
        progress=0,
    )
    session.add(task)
    await session.flush()

    retry_retrieval = dict(parent.retrieval_config or {})
    retry_snapshot = dict(parent.config_snapshot or {})
    retry_snapshot["retrieval_config"] = retry_retrieval
    retry_snapshot["judge_config"] = retry_judge
    retry_snapshot["metric_versions"] = expected_versions
    if FAITHFULNESS_STRICT_METRIC in expected:
        retry_snapshot["derived_metrics"] = [FAITHFULNESS_STRICT_METRIC]

    run = RagEvaluationRun(
        id=new_run_id,
        user_id=user.id,
        task_id=task.id,
        parent_run_id=parent.id,
        attempt=parent.attempt + 1,
        retry_scope="failed_only",
        dataset_id=parent.dataset_id,
        dataset_name=parent.dataset_name,
        dataset_version_id=parent.dataset_version_id,
        dataset_checksum=parent.dataset_checksum,
        execution_mode=parent.execution_mode,
        adapter=parent.adapter,
        target_id=parent.target_id,
        retrieval_config=retry_retrieval,
        judge_config=retry_judge,
        config_snapshot=retry_snapshot,
        item_selection={
            "mode": "failed_only",
            "parent_run_id": str(parent.id),
            "item_ids": [str(item) for item in candidates],
        },
        total_items=len(candidates),
        status=RUN_PENDING,
    )
    await repo.add_run(session, run)
    logger.info(
        "rag evaluation retry created run={} parent={} items={}",
        run.id,
        parent.id,
        run.total_items,
    )
    return run, task


def _first_float(*values: Any, default: float) -> float:
    for val in values:
        if val is not None:
            return float(val)
    return default


def _resolve_parent_thresholds(parent: RagEvaluationRun) -> dict[str, float]:
    snapshot_thresholds = (parent.config_snapshot or {}).get("thresholds") or {}
    if isinstance(snapshot_thresholds, dict) and snapshot_thresholds:
        return {str(k): float(v) for k, v in snapshot_thresholds.items()}
    return {
        metric: float(DEFAULT_THRESHOLDS[metric])
        for metric in expected_metrics(parent)
        if metric in DEFAULT_THRESHOLDS
    }


def select_badcase_item_ids(
    parent: RagEvaluationRun,
    parent_results: Sequence[RagEvaluationResult],
    parent_reviews: Sequence[RagCaseReview],
    *,
    scope: str,
    explicit_item_ids: Sequence[uuid.UUID] | None = None,
) -> list[uuid.UUID]:
    """根据门禁阈值与人工复核记录筛选需要专项回归的 Badcase 条目 ID。"""
    parent_item_ids = [
        uuid.UUID(str(item)) for item in (parent.item_selection or {}).get("item_ids", [])
    ]
    parent_id_set = set(parent_item_ids)
    if explicit_item_ids:
        invalid_ids = [str(item) for item in explicit_item_ids if item not in parent_id_set]
        if invalid_ids:
            raise RagEvaluationInvalidError(
                "item_ids 包含不属于原 Run 的条目",
                details={"missing": invalid_ids[:10]},
            )
        seen: set[uuid.UUID] = set()
        ordered: list[uuid.UUID] = []
        for item in explicit_item_ids:
            if item not in seen:
                seen.add(item)
                ordered.append(item)
        return ordered

    thresholds = _resolve_parent_thresholds(parent)
    by_item: dict[uuid.UUID, list[RagEvaluationResult]] = defaultdict(list)
    for row in parent_results:
        by_item[row.dataset_item_id].append(row)
    review_by_item: dict[uuid.UUID, RagCaseReview] = {
        row.dataset_item_id: row for row in parent_reviews
    }

    selected: list[uuid.UUID] = []
    for item_id in parent_item_ids:
        rows = by_item.get(item_id, [])
        thresholded = [r for r in rows if r.metric_name in thresholds]
        has_error = any(is_invalid_result(r) or is_execution_failed(r) for r in thresholded)
        below_threshold = any(
            r.status == "evaluated"
            and r.score is not None
            and float(r.score) < thresholds[r.metric_name]
            for r in thresholded
        )
        gate_fail = bool(thresholded and (has_error or below_threshold))

        review = review_by_item.get(item_id)
        review_fail = review is not None and review.verdict == "fail"
        review_pass = review is not None and review.verdict == "pass"

        if scope == "gate_failed":
            matched = gate_fail
        elif scope == "review_failed":
            matched = review_fail
        else:
            matched = review_fail or (gate_fail and not review_pass)

        if matched:
            selected.append(item_id)
    return selected


async def rerun_badcases(
    session: AsyncSession,
    *,
    user: User,
    run_id: uuid.UUID,
    payload: RagBadcaseRerunRequest,
) -> tuple[RagEvaluationRun, Task]:
    """针对已完成 Run 中的 Badcase 发起可调参的专项回归子 Run（不复用旧 Trace）。"""
    parent = await get_run(session, user=user, run_id=run_id)
    if parent.status not in TERMINAL_RUN_STATUSES:
        raise RagEvaluationConflictError(
            "原评测尚未结束，不能发起 Badcase 专项回归",
            details={"status": parent.status},
        )

    parent_results = await repo.results_for_run(session, parent.id)
    parent_reviews = await repo.list_case_reviews(session, parent.id)
    selected_ids = select_badcase_item_ids(
        parent,
        parent_results,
        parent_reviews,
        scope=payload.scope,
        explicit_item_ids=payload.item_ids,
    )
    if not selected_ids:
        raise RagEvaluationInvalidError(
            "原 Run 当前没有符合条件的 Badcase",
            details={"run_id": str(parent.id), "scope": payload.scope},
        )
    if len(selected_ids) > settings.RAG_EVAL_MAX_ITEMS:
        raise RagEvaluationInvalidError(
            "Badcase 条目数超过单次评测上限",
            details={"count": len(selected_ids), "max_items": settings.RAG_EVAL_MAX_ITEMS},
        )

    parent_snapshot = dict(parent.config_snapshot or {})
    parent_ret = dict(parent.retrieval_config or {})
    parent_tuning = dict(parent_snapshot.get("tuning") or {})

    top_k = (
        payload.top_k
        if payload.top_k is not None
        else int(parent_tuning.get("top_k") or parent_ret.get("top_k") or 5)
    )
    precision_mode = str(
        parent_tuning.get("precision_mode") or parent_ret.get("precision_mode") or "at_k"
    )
    split = str(parent_snapshot.get("split") or parent_ret.get("split") or "test")
    category = parent_snapshot.get("category") or parent_ret.get("category")
    raw_ds = parent_ret.get("datasource_id")
    datasource_id = uuid.UUID(str(raw_ds)) if raw_ds else None

    retrieval_mode = (
        payload.retrieval_mode
        if payload.retrieval_mode is not None
        else str(
            parent_tuning.get("retrieval_mode") or parent_ret.get("retrieval_mode") or "hybrid"
        )
    )
    hybrid_alpha = _first_float(
        payload.hybrid_alpha,
        parent_tuning.get("hybrid_alpha"),
        parent_ret.get("hybrid_alpha"),
        default=0.6,
    )
    score_threshold = _first_float(
        payload.score_threshold,
        parent_tuning.get("score_threshold"),
        parent_ret.get("score_threshold"),
        default=0.0,
    )
    synthesis_mode = (
        payload.synthesis_mode
        if payload.synthesis_mode is not None
        else str(
            parent_tuning.get("synthesis_mode") or parent_ret.get("synthesis_mode") or "extractive"
        )
    )
    temperature = _first_float(
        payload.temperature,
        parent_tuning.get("temperature"),
        parent_ret.get("temperature"),
        default=0.1,
    )
    prompt_template = (
        payload.prompt_template
        if payload.prompt_template is not None
        else str(
            parent_tuning.get("prompt_template")
            or parent_ret.get("prompt_template")
            or "strict_grounded"
        )
    )
    system_prompt = (
        payload.system_prompt
        if payload.system_prompt is not None
        else parent_ret.get("system_prompt")
    )
    if synthesis_mode == "llm" and prompt_template == "custom" and not system_prompt:
        raise RagEvaluationInvalidError("custom 模板必须提供 system_prompt")

    new_retrieval = build_retrieval_config(
        adapter=parent.adapter,
        top_k=top_k,
        precision_mode=precision_mode,
        split=split,
        datasource_id=datasource_id,
        category=category,
        retrieval_mode=retrieval_mode,
        hybrid_alpha=hybrid_alpha,
        score_threshold=score_threshold,
        synthesis_mode=synthesis_mode,
        temperature=temperature,
        prompt_template=prompt_template,
        system_prompt=system_prompt,
    )
    if parent.adapter == "http_target" and parent.target_id is not None:
        new_retrieval["target_id"] = str(parent.target_id)
        if parent_ret.get("target_name"):
            new_retrieval["target_name"] = parent_ret["target_name"]

    new_snapshot = dict(parent_snapshot)
    new_snapshot["retrieval_config"] = new_retrieval
    new_snapshot["tuning"] = {
        "top_k": top_k,
        "precision_mode": precision_mode,
        "retrieval_mode": retrieval_mode,
        "hybrid_alpha": hybrid_alpha,
        "score_threshold": score_threshold,
        "synthesis_mode": synthesis_mode,
        "temperature": temperature,
        "prompt_template": prompt_template,
        "category": category,
    }
    if payload.thresholds is not None:
        new_snapshot["thresholds"] = dict(payload.thresholds)

    new_run_id = uuid.uuid4()
    task = Task(
        task_type="rag_eval",
        task_name="RAG Badcase 专项回归",
        user_id=user.id,
        params={"run_id": str(new_run_id), "parent_run_id": str(parent.id)},
        status="pending",
        progress=0,
    )
    session.add(task)
    await session.flush()

    run = RagEvaluationRun(
        id=new_run_id,
        user_id=user.id,
        task_id=task.id,
        parent_run_id=parent.id,
        attempt=1,
        retry_scope="all",
        dataset_id=parent.dataset_id,
        dataset_name=parent.dataset_name,
        dataset_version_id=parent.dataset_version_id,
        dataset_checksum=parent.dataset_checksum,
        execution_mode=parent.execution_mode,
        adapter=parent.adapter,
        target_id=parent.target_id,
        retrieval_config=new_retrieval,
        judge_config=dict(parent.judge_config or {}),
        config_snapshot=new_snapshot,
        item_selection={
            "mode": "badcase_rerun",
            "scope": payload.scope,
            "parent_run_id": str(parent.id),
            "item_ids": [str(item) for item in selected_ids],
        },
        total_items=len(selected_ids),
        status=RUN_PENDING,
    )
    await repo.add_run(session, run)
    logger.info(
        "rag evaluation badcase rerun created run={} parent={} scope={} items={}",
        run.id,
        parent.id,
        payload.scope,
        run.total_items,
    )
    return run, task


# --------------------------------------------------------------------------- 执行辅助


async def select_items(session: AsyncSession, run: RagEvaluationRun) -> list[QaDatasetItem]:
    ids = [uuid.UUID(str(item)) for item in (run.item_selection or {}).get("item_ids", [])]
    if not ids:
        return []
    by_id = await qa_repo.get_items_by_ids(session, ids)
    return [by_id[item_id] for item_id in ids if item_id in by_id]


# --------------------------------------------------------------------------- 收尾 / 聚合


def _rows_by_item_payload(
    results: Sequence[RagEvaluationResult],
) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in results:
        grouped[str(row.dataset_item_id)].append(
            {
                "metric_name": row.metric_name,
                "status": row.status,
                "score": row.score,
                "details": row.details,
            }
        )
    return grouped


def _item_payload(item: QaDatasetItem, *, actual_answer: str | None = None) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "item_key": item.item_key,
        "query": item.query,
        "gold_answer": item.gold_answer,
        "item_metadata": dict(item.item_metadata or {}),
        "actual_answer": actual_answer,
    }


def build_aggregate(
    run: RagEvaluationRun,
    results: Sequence[RagEvaluationResult],
    *,
    unprocessed_items: int,
    items: Sequence[QaDatasetItem] | None = None,
    traces: Mapping[uuid.UUID, RagTrace] | None = None,
) -> dict[str, Any]:
    total = run.total_items
    metrics = expected_metrics(run)
    prompt_version = judge_prompt_version_of(run)
    thresholds: dict[str, float] = {
        str(k): float(v) for k, v in ((run.config_snapshot or {}).get("thresholds") or {}).items()
    }
    grouped: dict[str, list[RagEvaluationResult]] = defaultdict(list)
    by_item: dict[uuid.UUID, list[RagEvaluationResult]] = defaultdict(list)
    for row in results:
        grouped[row.metric_name].append(row)
        by_item[row.dataset_item_id].append(row)

    metrics_payload: dict[str, Any] = {}
    for metric in metrics:
        rows = grouped.get(metric, [])
        evaluated = [row for row in rows if row.status == "evaluated" and row.score is not None]
        skipped = [row for row in rows if row.status == "skipped"]
        invalid = [row for row in rows if is_invalid_result(row)]
        failed = [row for row in rows if is_execution_failed(row)]
        mean = (
            round(
                sum(float(row.score) for row in evaluated if row.score is not None)
                / len(evaluated),
                6,
            )
            if evaluated
            else None
        )
        skip_reasons = Counter(row.skipped_reason or "unknown" for row in skipped)
        payload: dict[str, Any] = {
            "metric_version": metric_version_for(metric, prompt_version),
            "mean": mean,
            "evaluated": len(evaluated),
            "skipped": len(skipped),
            "invalid": len(invalid),
            "failed": len(failed),
            "coverage": round(len(evaluated) / total, 4) if total else 0.0,
            "skip_reasons": dict(skip_reasons),
        }
        if metric in thresholds:
            threshold = thresholds[metric]
            passed_count = sum(1 for row in evaluated if float(row.score or 0.0) >= threshold)
            payload["threshold"] = threshold
            payload["passed"] = passed_count
            payload["pass_rate"] = round(passed_count / len(evaluated), 6) if evaluated else None
        if metric == "faithfulness":
            supported_count = sum(
                int((row.details or {}).get("supported_count") or 0) for row in evaluated
            )
            unsupported_count = sum(
                int((row.details or {}).get("unsupported_count") or 0) for row in evaluated
            )
            insufficient_count = sum(
                int((row.details or {}).get("insufficient_evidence_count") or 0)
                for row in evaluated
            )
            denom = supported_count + unsupported_count + insufficient_count
            payload.update(
                {
                    "supported_count": supported_count,
                    "unsupported_count": unsupported_count,
                    "insufficient_count": insufficient_count,
                    "insufficient_ratio": (round(insufficient_count / denom, 6) if denom else None),
                    "all_insufficient_count": sum(
                        1 for row in evaluated if (row.details or {}).get("all_insufficient")
                    ),
                }
            )
        metrics_payload[metric] = payload

    gate_payload: dict[str, Any] | None = None
    if thresholds:
        passed_cases = 0
        failed_cases = 0
        for item_rows in by_item.values():
            thresholded = [r for r in item_rows if r.metric_name in thresholds]
            if not thresholded:
                continue
            has_error = any(is_invalid_result(r) or is_execution_failed(r) for r in thresholded)
            evaluated_rows = [
                r for r in thresholded if r.status == "evaluated" and r.score is not None
            ]
            if has_error:
                failed_cases += 1
            elif evaluated_rows and all(
                float(r.score or 0.0) >= thresholds[r.metric_name] for r in evaluated_rows
            ):
                passed_cases += 1
            elif evaluated_rows:
                failed_cases += 1
        evaluated_cases = passed_cases + failed_cases
        gate_payload = {
            "thresholds": thresholds,
            "passed_cases": passed_cases,
            "failed_cases": failed_cases,
            "evaluated_cases": evaluated_cases,
            "pass_rate": round(passed_cases / evaluated_cases, 6) if evaluated_cases else None,
        }

    evaluated_items = (
        run.evaluated_items
        if getattr(run, "evaluated_items", None) is not None
        else run.completed_items
    ) or 0
    invalid_items = getattr(run, "invalid_items", 0) or 0
    failed_items = getattr(run, "failed_items", 0) or 0
    skipped_items = getattr(run, "skipped_items", 0) or 0
    processed = evaluated_items + invalid_items + failed_items + skipped_items
    judge_cache_hits = sum(
        1
        for row in results
        if row.metric_name in RAG_JUDGE_METRICS and bool((row.details or {}).get("cache_hit"))
    )
    judge_cache_misses = sum(
        1
        for row in results
        if row.metric_name in RAG_JUDGE_METRICS
        and row.status in ("evaluated", "invalid", "failed")
        and not bool((row.details or {}).get("cache_hit"))
    )
    judge_cache_total = judge_cache_hits + judge_cache_misses
    aggregate: dict[str, Any] = {
        "dataset_id": str(run.dataset_id) if run.dataset_id else None,
        "dataset_name": run.dataset_name,
        "dataset_version_id": str(run.dataset_version_id),
        "execution_mode": run.execution_mode,
        "adapter": run.adapter,
        "items": {
            "total": total,
            "evaluated": evaluated_items,
            "invalid": invalid_items,
            "failed": failed_items,
            "skipped": skipped_items,
            "unprocessed": unprocessed_items,
            "processed": processed,
            "completed": run.completed_items,
            "completion_rate": round(processed / total, 6) if total else 0.0,
            "success_rate": round(evaluated_items / total, 6) if total else 0.0,
        },
        "metrics": metrics_payload,
        "judge_cache": {
            "enabled": use_judge_cache_of(run) and settings.RAG_JUDGE_CACHE_ENABLED,
            "hits": judge_cache_hits,
            "misses": judge_cache_misses,
            "hit_rate": (
                round(judge_cache_hits / judge_cache_total, 4) if judge_cache_total > 0 else 0.0
            ),
        },
    }
    if gate_payload is not None:
        aggregate["gate"] = gate_payload

    if items is not None:
        trace_map = traces or {}
        trace_by_item: dict[str, RagTrace] = {}
        for row in results:
            if row.trace_id and row.trace_id in trace_map:
                trace_by_item[str(row.dataset_item_id)] = trace_map[row.trace_id]

        context_present_items = sum(
            1
            for item in items
            if str(item.id) in trace_by_item
            and bool(trace_by_item[str(item.id)].retrieved_contexts)
        )
        rows_by_item_dict = _rows_by_item_payload(results)
        item_dicts = [
            _item_payload(
                item,
                actual_answer=(
                    trace_by_item[str(item.id)].answer if str(item.id) in trace_by_item else None
                ),
            )
            for item in items
        ]
        symptom_counts: Counter[str] = Counter()
        root_cause_counts: Counter[str] = Counter()
        for item_dict in item_dicts:
            metric_row_dicts: list[dict[str, Any]] = rows_by_item_dict.get(item_dict["id"], [])
            by_metric_map: dict[str, dict[str, Any]] = {
                str(r["metric_name"]): r for r in metric_row_dicts
            }
            corr: dict[str, Any] = by_metric_map.get("answer_correctness") or {}
            rel: dict[str, Any] = by_metric_map.get("answer_relevancy") or {}
            faith: dict[str, Any] = by_metric_map.get("faithfulness") or {}
            hit: dict[str, Any] = by_metric_map.get("hit_rate") or {}
            recall: dict[str, Any] = by_metric_map.get("context_recall") or {}
            assertion: dict[str, Any] = by_metric_map.get(METRIC_ASSERTION_PASS) or {}
            corr_score = (
                float(corr["score"])
                if corr.get("status") == "evaluated" and corr.get("score") is not None
                else None
            )
            rel_score = (
                float(rel["score"])
                if rel.get("status") == "evaluated" and rel.get("score") is not None
                else None
            )
            faith_score = (
                float(faith["score"])
                if faith.get("status") == "evaluated" and faith.get("score") is not None
                else None
            )
            hit_score = (
                float(hit["score"])
                if hit.get("status") == "evaluated" and hit.get("score") is not None
                else None
            )
            recall_score = (
                float(recall["score"])
                if recall.get("status") == "evaluated" and recall.get("score") is not None
                else None
            )
            sym = classify_blackbox_symptom(
                expected_behavior=(item_dict["item_metadata"] or {}).get("expected_behavior"),
                assertion_details=assertion.get("details"),
                correctness_score=corr_score,
                relevancy_score=rel_score,
                correctness_details=corr.get("details"),
                answer=item_dict.get("actual_answer"),
            )
            if sym:
                symptom_counts[sym] += 1
            trace_obj = trace_by_item.get(item_dict["id"])
            ctx_count = len(trace_obj.retrieved_contexts or []) if trace_obj else 0
            if ctx_count > 0:
                rc = classify_graybox_root_cause(
                    hit_rate_score=hit_score,
                    context_recall_score=recall_score,
                    faithfulness_score=faith_score,
                    correctness_score=corr_score,
                    correctness_details=corr.get("details"),
                    faithfulness_details=faith.get("details"),
                    retrieved_contexts_count=ctx_count,
                )
                if rc:
                    root_cause_counts[rc] += 1

        aggregate["epistemic_boundary"] = build_epistemic_boundary(
            execution_mode=run.execution_mode,
            adapter=run.adapter,
            context_present_items=context_present_items,
            total_items=len(items) or total,
        )
        aggregate["by_probe_type"] = build_probe_breakdown(
            item_dicts, rows_by_item_dict, thresholds=thresholds
        )
        aggregate["abstention"] = build_abstention_stats(
            item_dicts, rows_by_item_dict, thresholds=thresholds
        )
        aggregate["symptom_distribution"] = dict(symptom_counts)
        if context_present_items > 0:
            aggregate["auto_root_cause_distribution"] = dict(root_cause_counts)

    return aggregate


async def finalize_run(
    session: AsyncSession, run: RagEvaluationRun, *, stopped_reason: str | None = None
) -> RagEvaluationRun:
    results = await repo.results_for_run(session, run.id)
    expected = expected_metrics(run)
    by_item: dict[uuid.UUID, list[RagEvaluationResult]] = defaultdict(list)
    for row in results:
        by_item[row.dataset_item_id].append(row)

    evaluated_items = 0
    invalid_items = 0
    failed_items = 0
    skipped_items = 0
    for rows in by_item.values():
        bucket = item_bucket(rows)
        if bucket == "failed":
            failed_items += 1
        elif bucket == "invalid":
            invalid_items += 1
        elif bucket == "evaluated":
            evaluated_items += 1
        else:
            skipped_items += 1

    unprocessed = max(0, run.total_items - len(by_item))
    run.evaluated_items = evaluated_items
    run.invalid_items = invalid_items
    run.failed_items = failed_items
    run.skipped_items = skipped_items
    run.unprocessed_items = unprocessed
    run.completed_items = evaluated_items

    # Run 状态：invalid 不是 execution failed；全部执行失败才算 failed。
    expected_total = len(expected) * run.total_items
    execution_failed_results = sum(1 for row in results if is_execution_failed(row))
    invalid_results = sum(1 for row in results if is_invalid_result(row))

    if run.status != RUN_CANCELLED:
        if stopped_reason == STOP_TIME_BUDGET and unprocessed > 0:
            run.status = RUN_PARTIAL_FAILED
            run.error_message = STOP_TIME_BUDGET
        elif run.total_items == 0:
            run.status = RUN_COMPLETED
        elif unprocessed > 0:
            run.status = RUN_PARTIAL_FAILED
        elif expected_total and execution_failed_results >= expected_total:
            run.status = RUN_FAILED
        elif execution_failed_results > 0 or invalid_results > 0:
            run.status = RUN_PARTIAL_FAILED
        else:
            run.status = RUN_COMPLETED
    if run.status != RUN_CANCELLED:
        run.completed_at = _now_naive()
    elif run.completed_at is None:
        run.completed_at = _now_naive()
    selected_items = await select_items(session, run)
    trace_map = await trace_repo.get_traces_by_ids(
        session, [row.trace_id for row in results if row.trace_id is not None]
    )
    run.aggregate = build_aggregate(
        run,
        results,
        unprocessed_items=unprocessed,
        items=selected_items,
        traces=trace_map,
    )
    await session.flush()
    logger.info(
        "rag evaluation finalized run={} status={} items={} evaluated={} invalid={} "
        "failed={} skipped={} unprocessed={}",
        run.id,
        run.status,
        run.total_items,
        evaluated_items,
        invalid_items,
        failed_items,
        skipped_items,
        unprocessed,
    )
    return run


# --------------------------------------------------------------------------- 跨 Run 汇总


async def summary(
    session: AsyncSession,
    *,
    user: User,
    dataset_id: uuid.UUID | None,
    execution_mode: str | None,
    adapter: str | None,
    limit: int = 1000,
) -> list[dict[str, Any]]:
    scope = None if user.role == "admin" else user.id
    runs = await repo.list_runs_for_summary(
        session,
        user_id=scope,
        dataset_id=dataset_id,
        execution_mode=execution_mode,
        adapter=adapter,
        limit=limit,
    )
    groups: dict[tuple, dict[str, Any]] = {}
    for run in runs:
        snapshot = run.config_snapshot or {}
        key = (
            str(run.dataset_id) if run.dataset_id else "",
            run.dataset_name,
            str(snapshot.get("dataset_source_type") or ""),
            run.execution_mode,
            run.adapter,
        )
        group = groups.setdefault(
            key,
            {
                "dataset_id": run.dataset_id,
                "dataset_name": run.dataset_name,
                "source_type": snapshot.get("dataset_source_type") or "",
                "execution_mode": run.execution_mode,
                "adapter": run.adapter,
                "run_count": 0,
                "total_items": 0,
                "metrics": {},
            },
        )
        group["run_count"] += 1
        group["total_items"] += run.total_items
        for metric, payload in ((run.aggregate or {}).get("metrics") or {}).items():
            slot = group["metrics"].setdefault(
                (metric, payload.get("metric_version") or ""),
                {
                    "metric_name": metric,
                    "metric_version": payload.get("metric_version") or "",
                    "weighted_sum": 0.0,
                    "evaluated": 0,
                    "skipped": 0,
                    "invalid": 0,
                    "failed": 0,
                    "supported_count": 0,
                    "unsupported_count": 0,
                    "insufficient_count": 0,
                    "all_insufficient_count": 0,
                    "skip_reasons": Counter(),
                },
            )
            if payload.get("mean") is not None:
                slot["weighted_sum"] += float(payload["mean"]) * int(payload["evaluated"])
            slot["evaluated"] += int(payload.get("evaluated") or 0)
            slot["skipped"] += int(payload.get("skipped") or 0)
            slot["invalid"] += int(payload.get("invalid") or 0)
            slot["failed"] += int(payload.get("failed") or 0)
            slot["supported_count"] += int(payload.get("supported_count") or 0)
            slot["unsupported_count"] += int(payload.get("unsupported_count") or 0)
            slot["insufficient_count"] += int(payload.get("insufficient_count") or 0)
            slot["all_insufficient_count"] += int(payload.get("all_insufficient_count") or 0)
            slot["skip_reasons"].update(payload.get("skip_reasons") or {})

    result: list[dict[str, Any]] = []
    for group in groups.values():
        metrics = []
        for slot in group["metrics"].values():
            evaluated = slot["evaluated"]
            mean = round(slot["weighted_sum"] / evaluated, 6) if evaluated else None
            metrics.append(
                {
                    "metric_name": slot["metric_name"],
                    "metric_version": slot["metric_version"],
                    "mean": mean,
                    "evaluated": evaluated,
                    "skipped": slot["skipped"],
                    "invalid": slot["invalid"],
                    "failed": slot["failed"],
                    "coverage": round(evaluated / group["total_items"], 4)
                    if group["total_items"]
                    else 0.0,
                    "insufficient_count": slot["insufficient_count"],
                    "insufficient_ratio": (
                        round(
                            slot["insufficient_count"]
                            / (
                                slot["supported_count"]
                                + slot["unsupported_count"]
                                + slot["insufficient_count"]
                            ),
                            6,
                        )
                        if (
                            slot["supported_count"]
                            + slot["unsupported_count"]
                            + slot["insufficient_count"]
                        )
                        else None
                    ),
                    "all_insufficient_count": slot["all_insufficient_count"],
                    "skip_reasons": dict(slot["skip_reasons"]),
                }
            )
        group["metrics"] = sorted(metrics, key=lambda item: item["metric_name"])
        result.append(group)
    return result


# --------------------------------------------------------------------------- stale 回收


async def recover_stale_runs(session: AsyncSession, *, now: datetime | None = None) -> int:
    """回收心跳超时的 Run。

    先用 **Run 级 advisory lock** 确认 Worker 真的不在了：锁被占用说明 Worker 仍存活
    （只是心跳落后），不得标记 failed，否则会和正在执行的 Worker 互相覆盖。
    """
    cutoff = (now or _now_naive()) - timedelta(seconds=settings.RAG_EVAL_STALE_SECONDS)
    stale = await repo.list_stale_runs(session, heartbeat_before=cutoff)
    recovered = 0
    for run in stale:
        lock = AdvisoryLock.for_run(run.id)
        if not await lock.acquire():
            logger.info(
                "rag evaluation stale but still locked, skip run={} last_heartbeat={}",
                run.id,
                run.last_heartbeat_at,
            )
            continue
        try:
            completed_at = _now_naive()
            updated_runs = await repo.mark_stale_run_failed(
                session,
                run_id=run.id,
                cutoff=cutoff,
                completed_at=completed_at,
            )
            if updated_runs != 1:
                continue
            if run.task_id is not None:
                await repo.mark_stale_task_failed(
                    session,
                    task_id=run.task_id,
                    completed_at=completed_at,
                )
            from app.services import audit_service

            await audit_service.record_high_risk(
                session,
                action="run.recovered_stale",
                resource_type="rag_evaluation_run",
                user_id=run.user_id,
                resource_id=run.id,
                details={"task_id": str(run.task_id) if run.task_id else None},
            )
            recovered += 1
            logger.warning(
                "rag evaluation stale recovered scope=system run={} task={} last_heartbeat={}",
                run.id,
                run.task_id,
                run.last_heartbeat_at,
            )
        except Exception as exc:  # noqa: BLE001 - 单条失败隔离，不影响其他 Run 回收
            logger.error(
                "rag evaluation stale recovery failed scope=system run={} error={}",
                run.id,
                exc,
            )
        finally:
            await lock.release()
    await session.flush()
    return recovered


# --------------------------------------------------------------------------- Case 人工复核 & 归因


async def list_case_reviews(
    session: AsyncSession, *, user: User, run_id: uuid.UUID
) -> tuple[list[RagCaseReview], dict[str, Any]]:
    await get_run(session, user=user, run_id=run_id)
    reviews = await repo.list_case_reviews(session, run_id)
    passed = sum(1 for row in reviews if row.verdict == "pass")
    failed = sum(1 for row in reviews if row.verdict == "fail")
    pending = sum(1 for row in reviews if row.verdict == "pending")
    by_root_cause: Counter[str] = Counter(row.root_cause for row in reviews if row.root_cause)
    by_symptom_tag: Counter[str] = Counter(row.symptom_tag for row in reviews if row.symptom_tag)
    summary = {
        "total_reviewed": passed + failed,
        "passed": passed,
        "failed": failed,
        "pending": pending,
        "by_root_cause": dict(by_root_cause),
        "by_symptom_tag": dict(by_symptom_tag),
    }
    return reviews, summary


async def upsert_case_review(
    session: AsyncSession,
    *,
    user: User,
    run_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: RagCaseReviewUpsert,
) -> RagCaseReview:
    run = await get_run(session, user=user, run_id=run_id)
    item = await qa_repo.get_item(session, item_id)
    if item is None or item.version_id != run.dataset_version_id:
        raise RagEvaluationNotFoundError(
            "Case 条目不属于该评测 Run",
            details={"run_id": str(run_id), "item_id": str(item_id)},
        )
    review = await repo.upsert_case_review(
        session,
        run_id=run.id,
        dataset_item_id=item.id,
        verdict=payload.verdict,
        root_cause=payload.root_cause,
        symptom_tag=payload.symptom_tag,
        human_score=payload.human_score,
        note=payload.note.strip() if payload.note else None,
        reviewed_by=user.id,
        reviewed_at=_now_naive(),
    )
    await session.flush()
    return review


async def promote_case_to_knowledge_gap(
    session: AsyncSession,
    *,
    user: User,
    run_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: RagPromoteGapRequest,
) -> tuple[KnowledgeGap, RagCaseReview]:
    run = await get_run(session, user=user, run_id=run_id)
    item = await qa_repo.get_item(session, item_id)
    if item is None or item.version_id != run.dataset_version_id:
        raise RagEvaluationNotFoundError(
            "Case 条目不属于该评测 Run",
            details={"run_id": str(run_id), "item_id": str(item_id)},
        )

    raw_ds = payload.datasource_id or (run.retrieval_config or {}).get("datasource_id")
    datasource_id: uuid.UUID | None = uuid.UUID(str(raw_ds)) if raw_ds else None
    if datasource_id is None:
        from app.services import datasource_service

        datasource_id = await datasource_service.resolve_kb_datasource_id(session, user=user)
    if datasource_id is None:
        raise RagEvaluationInvalidError("未找到可用的目标数据源，请先创建数据源或显式指定 datasource_id")

    datasource = await session.get(DataSource, datasource_id)
    if datasource is None or datasource.deleted_at is not None:
        raise RagEvaluationNotFoundError(
            "目标数据源不存在",
            details={"datasource_id": str(datasource_id)},
        )
    assert_owner(datasource.user_id, user)

    await knowledge_gaps_repo.upsert_many(
        session,
        datasource_id=datasource.id,
        gaps=[{"question": item.query, "priority": payload.priority}],
        task_id=run.task_id,
    )
    key = knowledge_gaps_repo.question_key(item.query)
    gap = await knowledge_gaps_repo.get_by_datasource_and_key(session, datasource.id, key)
    if gap is None:
        raise RagEvaluationInvalidError("写入知识盲区台账失败")

    existing = await repo.get_case_review(session, run_id=run.id, dataset_item_id=item.id)
    verdict = existing.verdict if existing and existing.verdict != "pending" else "fail"
    root_cause = (existing.root_cause if existing and existing.root_cause else None) or "kb_gap"
    review = await repo.upsert_case_review(
        session,
        run_id=run.id,
        dataset_item_id=item.id,
        verdict=verdict,
        root_cause=root_cause,
        human_score=existing.human_score if existing else None,
        note=existing.note if existing else None,
        reviewed_by=user.id,
        reviewed_at=_now_naive(),
        promoted_gap_id=gap.id,
    )
    await session.flush()
    return gap, review


def _metric_mean(aggregate: Mapping[str, Any] | None, metric_name: str) -> float | None:
    metrics = (aggregate or {}).get("metrics") or {}
    payload = metrics.get(metric_name)
    if not isinstance(payload, Mapping) or payload.get("mean") is None:
        return None
    return float(payload["mean"])


async def get_trends(
    session: AsyncSession,
    *,
    user: User,
    dataset_id: uuid.UUID,
    dataset_version_id: uuid.UUID | None = None,
    adapter: str | None = None,
    include_subset_runs: bool = False,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """按数据集返回多轮迭代效果趋势序列；默认隔离 badcase_rerun 局部子集。"""
    scope = None if user.role == "admin" else user.id
    clamped_limit = max(1, min(int(limit), 50))
    runs = await repo.list_runs_for_trends(
        session,
        user_id=scope,
        dataset_id=dataset_id,
        dataset_version_id=dataset_version_id,
        adapter=adapter,
        include_subset_runs=include_subset_runs,
        limit=clamped_limit,
    )
    points: list[dict[str, Any]] = []
    for run in runs:
        agg = run.aggregate or {}
        gate = agg.get("gate") or {}
        snapshot = run.config_snapshot or {}
        tuning = snapshot.get("tuning") or {}
        ret_cfg = run.retrieval_config or {}
        selection_mode = str((run.item_selection or {}).get("mode") or "all")
        raw_top_k = tuning.get("top_k") or ret_cfg.get("top_k")
        points.append(
            {
                "run_id": run.id,
                "created_at": run.created_at,
                "execution_mode": run.execution_mode,
                "adapter": run.adapter,
                "selection_mode": selection_mode,
                "total_items": run.total_items,
                "hit_rate": _metric_mean(agg, "hit_rate"),
                "mrr": _metric_mean(agg, "mrr"),
                "context_recall": _metric_mean(agg, "context_recall"),
                "faithfulness": _metric_mean(agg, "faithfulness"),
                "answer_correctness": _metric_mean(agg, "answer_correctness"),
                "answer_relevancy": _metric_mean(agg, "answer_relevancy"),
                "gate_pass_rate": (
                    float(gate["pass_rate"]) if gate.get("pass_rate") is not None else None
                ),
                "top_k": int(raw_top_k) if raw_top_k is not None else None,
                "retrieval_mode": tuning.get("retrieval_mode") or ret_cfg.get("retrieval_mode"),
                "synthesis_mode": tuning.get("synthesis_mode") or ret_cfg.get("synthesis_mode"),
                "prompt_template": tuning.get("prompt_template") or ret_cfg.get("prompt_template"),
            }
        )
    return points


async def get_calibration(
    session: AsyncSession,
    *,
    user: User,
    dataset_id: uuid.UUID | None = None,
    metric_name: str | None = None,
    days: int = 30,
) -> dict[str, Any]:
    """汇总人工复核与单指标对齐的 Judge 校准看板数据。"""
    scope = None if user.role == "admin" else user.id
    clamped_days = max(1, min(int(days), 365))
    since = _now_naive() - timedelta(days=clamped_days)
    reviews, judge_results = await repo.list_reviews_and_judge_scores_for_calibration(
        session,
        user_id=scope,
        dataset_id=dataset_id,
        since=since,
    )

    verdict_counts: dict[str, int] = {"pass": 0, "fail": 0, "pending": 0}
    root_cause_keys = (
        "retrieval_miss",
        "ranking_low",
        "hallucination",
        "kb_gap",
        "judge_error",
        "other",
    )
    root_cause_counts: dict[str, int] = {key: 0 for key in root_cause_keys}

    confirmed_reviews = 0
    judge_errors = 0
    for review in reviews:
        verdict = review.verdict if review.verdict in verdict_counts else "pending"
        verdict_counts[verdict] += 1
        if review.root_cause in root_cause_counts:
            root_cause_counts[review.root_cause] += 1
        if verdict in ("pass", "fail"):
            confirmed_reviews += 1
            if review.root_cause == "judge_error":
                judge_errors += 1

    judge_error_rate = round(judge_errors / confirmed_reviews, 6) if confirmed_reviews > 0 else None

    scores_by_pair: dict[tuple[uuid.UUID, uuid.UUID], dict[str, float]] = defaultdict(dict)
    for row in judge_results:
        if (
            row.derived_from_result_id is None
            and row.metric_name in RAG_JUDGE_METRICS
            and row.score is not None
        ):
            scores_by_pair[(row.run_id, row.dataset_item_id)][row.metric_name] = float(row.score)

    abs_errors: list[float] = []
    biases: list[float] = []
    used_direct_correctness = 0
    used_fallback_mean = 0
    for review in reviews:
        if review.human_score is None:
            continue
        pair_scores = scores_by_pair.get((review.run_id, review.dataset_item_id))
        if not pair_scores:
            continue
        judge_score: float | None = None
        if metric_name is not None:
            judge_score = pair_scores.get(metric_name)
        else:
            if "answer_correctness" in pair_scores:
                judge_score = pair_scores["answer_correctness"]
                used_direct_correctness += 1
            else:
                primary_vals = [pair_scores[m] for m in RAG_JUDGE_METRICS if m in pair_scores]
                if primary_vals:
                    judge_score = sum(primary_vals) / len(primary_vals)
                    used_fallback_mean += 1
        if judge_score is None:
            continue
        diff = float(judge_score) - float(review.human_score)
        abs_errors.append(abs(diff))
        biases.append(diff)

    paired_count = len(abs_errors)
    if metric_name is not None:
        aligned_metric = metric_name
    elif paired_count == 0:
        aligned_metric = "answer_correctness"
    elif used_direct_correctness > 0 and used_fallback_mean == 0:
        aligned_metric = "answer_correctness"
    elif used_direct_correctness == 0 and used_fallback_mean > 0:
        aligned_metric = "primary_judge_mean"
    else:
        aligned_metric = "answer_correctness_or_judge_mean"

    return {
        "dataset_id": dataset_id,
        "days": clamped_days,
        "total_reviews": len(reviews),
        "confirmed_reviews": confirmed_reviews,
        "verdict_counts": verdict_counts,
        "root_cause_counts": root_cause_counts,
        "judge_error_rate": judge_error_rate,
        "score_alignment": {
            "paired_count": paired_count,
            "aligned_metric": aligned_metric,
            "mae": round(sum(abs_errors) / paired_count, 6) if paired_count > 0 else None,
            "mean_bias": round(sum(biases) / paired_count, 6) if paired_count > 0 else None,
        },
    }


async def import_byo_traces(
    session: AsyncSession, *, user: User, payload: RagByoImportRequest
) -> tuple[RagEvaluationRun, Task, dict[str, Any]]:
    """导入外部离线日志并创建 BYO-Traces 评测 Run（自动适配黑盒 / 灰盒指标）。"""
    dataset, version = await _dataset_bundle(
        session, version_id=payload.dataset_version_id, user=user
    )
    if version.status != "published":
        raise RagEvaluationConflictError(
            "数据集版本未发布，不能导入外部日志评测",
            details={"version_id": str(version.id), "status": version.status},
        )
    if len(payload.traces) > settings.RAG_EVAL_MAX_ITEMS:
        raise RagEvaluationInvalidError(
            "单次导入评测条目数超过上限",
            details={"count": len(payload.traces), "max_items": settings.RAG_EVAL_MAX_ITEMS},
        )

    all_items = await qa_repo.list_all_items(session, version.id)
    by_key = {ds_item.item_key: ds_item for ds_item in all_items}
    by_norm_query: dict[str, QaDatasetItem] = {}
    for ds_item in all_items:
        norm = normalize_text(ds_item.query)
        if norm and norm not in by_norm_query:
            by_norm_query[norm] = ds_item

    matched_entries: list[tuple[QaDatasetItem, Any, list[dict[str, Any]]]] = []
    seen_item_ids: set[uuid.UUID] = set()
    unmatched_count = 0
    for entry in payload.traces:
        matched_item: QaDatasetItem | None = None
        if entry.item_key and entry.item_key.strip():
            matched_item = by_key.get(entry.item_key.strip())
        if matched_item is None and entry.query and entry.query.strip():
            matched_item = by_norm_query.get(normalize_text(entry.query))
        if matched_item is None or matched_item.id in seen_item_ids:
            unmatched_count += 1
            continue
        seen_item_ids.add(matched_item.id)
        ctxs = normalize_contexts(entry.retrieved_contexts)
        matched_entries.append((matched_item, entry, ctxs))

    if not matched_entries:
        raise RagEvaluationInvalidError(
            "未能匹配到数据集题目（请提供有效的 item_key 或 query）",
            details={"dataset_version_id": str(version.id), "total_submitted": len(payload.traces)},
        )

    with_contexts_count = sum(1 for _, _, ctxs in matched_entries if ctxs)
    if with_contexts_count == 0:
        detected_mode = "blackbox"
    elif with_contexts_count >= len(matched_entries):
        detected_mode = "graybox"
    else:
        detected_mode = "partial_graybox"

    metrics = list(payload.metrics or []) if payload.include_retrieval_metrics else []
    judge_metrics = list(payload.judge_metrics or [])
    selected_items = [item for item, _, _ in matched_entries]
    deterministic_metrics = (
        [METRIC_ASSERTION_PASS]
        if any((item.item_metadata or {}).get("assertions") for item in selected_items)
        else []
    )
    retrieval_config = build_retrieval_config(
        adapter="byo_trace",
        top_k=payload.top_k,
        precision_mode=payload.precision_mode,
        split="all",
        evidence_match_mode=payload.evidence_match_mode,
    )
    if payload.source_label:
        retrieval_config["source_label"] = payload.source_label

    run_id = uuid.uuid4()
    judge_config, config_snapshot = _prepare_judge_and_snapshot(
        dataset=dataset,
        version=version,
        execution_mode="query",
        adapter="byo_trace",
        split="all",
        limit=len(matched_entries),
        include_retrieval_metrics=payload.include_retrieval_metrics,
        metrics=metrics,
        judge_metrics=judge_metrics,
        deterministic_metrics=deterministic_metrics,
        judge_prompt_version=payload.judge_prompt_version,
        retrieval_config=retrieval_config,
        thresholds=payload.thresholds,
        use_judge_cache=payload.use_judge_cache,
        extra_snapshot={
            "byo_import": {
                "source_label": payload.source_label,
                "matched_items": len(matched_entries),
                "unmatched_count": unmatched_count,
                "with_contexts_count": with_contexts_count,
                "detected_mode": detected_mode,
            }
        },
    )

    task = Task(
        task_type="rag_eval",
        task_name="BYO-Traces 离线评测",
        user_id=user.id,
        params={"run_id": str(run_id), "adapter": "byo_trace"},
        status="pending",
        progress=0,
    )
    session.add(task)
    await session.flush()

    traces = [
        RagTrace(
            user_id=user.id,
            dataset_item_id=item.id,
            task_id=task.id,
            idempotency_key=f"rag_eval:{run_id}:{item.id}",
            adapter="byo_trace",
            mode="query",
            context_source="byo_trace" if ctxs else "none",
            query=item.query,
            answer=entry.answer.strip(),
            retrieved_contexts=ctxs,
            retrieval_config=retrieval_config,
            model_config={
                k: v
                for k, v in (
                    ("model", entry.model),
                    ("source_label", payload.source_label),
                )
                if v
            },
            latency_ms=entry.latency_ms,
            missing=[] if ctxs else ["retrieved_contexts"],
            status="success",
        )
        for item, entry, ctxs in matched_entries
    ]
    await trace_repo.add_traces(session, traces)

    run = RagEvaluationRun(
        id=run_id,
        user_id=user.id,
        task_id=task.id,
        attempt=1,
        retry_scope="all",
        dataset_id=dataset.id,
        dataset_name=dataset.name,
        dataset_version_id=version.id,
        dataset_checksum=version.checksum,
        execution_mode="query",
        adapter="byo_trace",
        target_id=None,
        retrieval_config=retrieval_config,
        judge_config=judge_config,
        config_snapshot=config_snapshot,
        item_selection={
            "mode": "byo_import",
            "split": "all",
            "item_ids": [str(item.id) for item in selected_items],
        },
        total_items=len(matched_entries),
        status=RUN_PENDING,
    )
    await repo.add_run(session, run)
    return (
        run,
        task,
        {
            "matched_items": len(matched_entries),
            "unmatched_count": unmatched_count,
            "with_contexts_count": with_contexts_count,
            "detected_mode": detected_mode,
        },
    )


async def get_remediation_plan(
    session: AsyncSession, *, user: User, run_id: uuid.UUID
) -> dict[str, Any]:
    """生成可交付给第三方团队的《RAG 知识库优化整改清单》。"""
    run = await get_run(session, user=user, run_id=run_id)
    items = await select_items(session, run)
    results = await repo.results_for_run(session, run.id)
    reviews = await repo.list_case_reviews(session, run.id)
    trace_map = await trace_repo.get_traces_by_ids(
        session, [row.trace_id for row in results if row.trace_id is not None]
    )

    rows_by_item = _rows_by_item_payload(results)
    reviews_by_item = {
        str(rev.dataset_item_id): {
            "verdict": rev.verdict,
            "root_cause": rev.root_cause,
            "symptom_tag": rev.symptom_tag,
        }
        for rev in reviews
    }
    trace_by_item_id: dict[str, RagTrace] = {}
    for row in results:
        if row.trace_id and row.trace_id in trace_map:
            trace_by_item_id[str(row.dataset_item_id)] = trace_map[row.trace_id]

    traces_by_item = {
        item_id: {
            "answer": trace.answer,
            "retrieved_contexts": list(trace.retrieved_contexts or []),
        }
        for item_id, trace in trace_by_item_id.items()
    }
    item_dicts = [_item_payload(item) for item in items]
    thresholds = {
        str(k): float(v) for k, v in ((run.config_snapshot or {}).get("thresholds") or {}).items()
    }
    return build_remediation_plan(
        run_id=str(run.id),
        dataset_name=run.dataset_name,
        execution_mode=run.execution_mode,
        adapter=run.adapter,
        items=item_dicts,
        rows_by_item=rows_by_item,
        reviews_by_item=reviews_by_item,
        traces_by_item=traces_by_item,
        thresholds=thresholds,
    )


async def compare_runs(
    session: AsyncSession,
    *,
    user: User,
    baseline_run_id: uuid.UUID,
    candidate_run_id: uuid.UUID,
) -> dict[str, Any]:
    """纵向复测四态对比：比较同一数据集基线 Run 与整改后候选 Run 的逐题迁移。"""
    baseline = await get_run(session, user=user, run_id=baseline_run_id)
    candidate = await get_run(session, user=user, run_id=candidate_run_id)
    if baseline.dataset_id != candidate.dataset_id:
        raise RagEvaluationInvalidError(
            "基线与候选 Run 必须属于同一评测数据集",
            details={
                "baseline_dataset_id": str(baseline.dataset_id),
                "candidate_dataset_id": str(candidate.dataset_id),
            },
        )

    base_items = await select_items(session, baseline)
    cand_items = await select_items(session, candidate)
    items_by_id: dict[str, dict[str, Any]] = {}
    for item in [*base_items, *cand_items]:
        items_by_id.setdefault(str(item.id), _item_payload(item))

    base_results = await repo.results_for_run(session, baseline.id)
    cand_results = await repo.results_for_run(session, candidate.id)
    thresholds = {
        str(k): float(v)
        for k, v in (
            (candidate.config_snapshot or {}).get("thresholds")
            or (baseline.config_snapshot or {}).get("thresholds")
            or {}
        ).items()
    }
    return build_longitudinal_compare(
        baseline_run={
            "id": baseline.id,
            "dataset_id": baseline.dataset_id,
            "aggregate": baseline.aggregate,
        },
        candidate_run={
            "id": candidate.id,
            "dataset_id": candidate.dataset_id,
            "aggregate": candidate.aggregate,
        },
        items_by_id=items_by_id,
        baseline_rows_by_item=_rows_by_item_payload(base_results),
        candidate_rows_by_item=_rows_by_item_payload(cand_results),
        thresholds=thresholds,
    )


async def create_gate_run(
    session: AsyncSession,
    *,
    user: User,
    payload: RagGateCreateRequest,
) -> tuple[RagEvaluationRun, Task, uuid.UUID | None]:
    """创建 CI/CD 回归门禁 Run（自动解析基线并持久化 gate_policy 快照）。"""
    dataset, _version = await _dataset_bundle(
        session, version_id=payload.dataset_version_id, user=user
    )

    baseline_id = payload.gate_policy.baseline_run_id
    if baseline_id is not None:
        baseline = await get_run(session, user=user, run_id=baseline_id)
        if baseline.dataset_id != dataset.id:
            raise RagEvaluationInvalidError(
                "指定的基线 Run 与当前评测数据集不一致",
                details={
                    "baseline_run_id": str(baseline_id),
                    "baseline_dataset_id": str(baseline.dataset_id),
                    "dataset_id": str(dataset.id),
                },
            )
    else:
        latest_baseline = await repo.find_latest_completed_baseline(
            session,
            user_id=user.id,
            dataset_id=dataset.id,
            adapter=payload.adapter,
            target_id=payload.target_id,
        )
        baseline_id = latest_baseline.id if latest_baseline is not None else None

    policy_snapshot = payload.gate_policy.model_dump(mode="json")
    policy_snapshot["baseline_run_id"] = str(baseline_id) if baseline_id is not None else None

    run, task = await create_run(
        session,
        user=user,
        payload=payload,
        gate_policy=policy_snapshot,
    )
    return run, task, baseline_id


async def get_gate_report(
    session: AsyncSession,
    *,
    user: User,
    run_id: uuid.UUID,
    baseline_run_id: uuid.UUID | None = None,
    base_ui_url: str | None = None,
) -> dict[str, Any]:
    """计算并返回指定 Run 的 CI/CD 回归门禁报告与 PR 评论 Markdown。"""
    run = await get_run(session, user=user, run_id=run_id)
    snapshot = dict(run.config_snapshot or {})
    stored_policy = snapshot.get("gate_policy")
    if isinstance(stored_policy, dict):
        policy = dict(stored_policy)
    else:
        policy = {
            "absolute_floors": dict(snapshot.get("thresholds") or {}),
            "max_relative_drop": {},
            "max_regressed_cases": None,
            "max_invalid_rate": 0.05,
            "fail_on_partial": True,
        }

    effective_baseline_id = baseline_run_id
    if effective_baseline_id is None and policy.get("baseline_run_id"):
        try:
            effective_baseline_id = uuid.UUID(str(policy["baseline_run_id"]))
        except ValueError:
            effective_baseline_id = None

    baseline_run: RagEvaluationRun | None = None
    compare_data: dict[str, Any] | None = None
    if effective_baseline_id is not None and effective_baseline_id != run.id:
        try:
            baseline_run = await get_run(session, user=user, run_id=effective_baseline_id)
        except RagEvaluationNotFoundError:
            baseline_run = None

        if baseline_run is not None and run.status not in (RUN_PENDING, RUN_RUNNING):
            compare_data = await compare_runs(
                session,
                user=user,
                baseline_run_id=baseline_run.id,
                candidate_run_id=run.id,
            )

    return evaluate_gate(
        run_id=str(run.id),
        dataset_name=run.dataset_name,
        run_status=run.status,
        run_aggregate=run.aggregate,
        total_items=int(run.total_items or 0),
        invalid_items=int(run.invalid_items or 0),
        failed_items=int(run.failed_items or 0),
        gate_policy=policy,
        baseline_run_id=str(baseline_run.id) if baseline_run is not None else None,
        baseline_aggregate=baseline_run.aggregate if baseline_run is not None else None,
        compare_data=compare_data,
        base_ui_url=base_ui_url,
    )


__all__ = [
    "RETRIEVAL_METRIC_VERSION",
    "RUN_CANCELLED",
    "RUN_COMPLETED",
    "RUN_FAILED",
    "RUN_PARTIAL_FAILED",
    "RUN_PENDING",
    "RUN_RUNNING",
    "STOP_CANCELLED",
    "STOP_TIME_BUDGET",
    "TERMINAL_RUN_STATUSES",
    "build_judge_config",
    "build_retrieval_config",
    "build_aggregate",
    "cancel_run",
    "compare_runs",
    "create_gate_run",
    "create_run",
    "evidence_match_mode_of",
    "expected_metrics",
    "finalize_run",
    "get_calibration",
    "get_gate_report",
    "get_remediation_plan",
    "get_run",
    "get_trends",
    "import_byo_traces",
    "judge_prompt_version_of",
    "list_case_reviews",
    "list_results",
    "list_runs",
    "metric_version_for",
    "now_naive",
    "precision_mode_of",
    "promote_case_to_knowledge_gap",
    "recover_stale_runs",
    "rerun_badcases",
    "retry_run",
    "run_assertions_of",
    "select_badcase_item_ids",
    "select_items",
    "summary",
    "top_k_of",
    "upsert_case_review",
    "use_judge_cache_of",
]
