"""RAG Judge 编排入口：对单条 RagTrace 执行多指标评测（拆分自 rag_judge_service，P2-6）。"""
from __future__ import annotations

import math
import time
from collections.abc import Sequence

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.rag_judge_agent import RagJudgeAgent, resolve_prompt_version
from app.core.config import settings
from app.core.exceptions import LLMCredentialInvalidError, LLMCredentialNotConfiguredError
from app.models import QaDatasetItem, RagTrace
from app.ports.cache import EvalCachePort
from app.schemas.agents.rag_judge import (
    FAITHFULNESS_STRICT_METRIC,
    JUDGE_SCHEMA_V3,
    RAG_JUDGE_METRICS,
    RagJudgeMetric,
    judge_schema_version,
    metric_version_for_prompt,
)
from app.services.credential_service import credential_service
from app.services.rag_judge.cache import (
    build_judge_cache_key,
    default_eval_cache,
    deserialize_cached_outcomes,
    resolve_judge_model_identity,
    serialize_cached_outcomes,
)
from app.services.rag_judge.faithfulness_v2 import _faithfulness_score
from app.services.rag_judge.faithfulness_v3 import (
    _faithfulness_score_v3,
    _strict_from_outcome,
    _v3_outcome,
)
from app.services.rag_judge.models import (
    AgentFactory,
    JudgeOutcome,
    _agent_contract_details,
    _contexts_from_trace,
    _failure_fields,
    _gold_answer_of,
    _judge_config,
    _payload,
    _skip_reason,
    _skipped,
    _truncate_raw,
    _usage_details,
)


async def judge_trace(
    session: AsyncSession | None,
    *,
    trace: RagTrace,
    item: QaDatasetItem | None = None,
    metrics: Sequence[RagJudgeMetric] | None = None,
    agent_factory: AgentFactory | None = None,
    prompt_version: str | None = None,
    schema_version: str | None = None,
    use_cache: bool = False,
    cache: EvalCachePort | None = None,
) -> list[JudgeOutcome]:
    """对一条 Trace 执行指定指标；返回按 ``RAG_JUDGE_METRICS`` 顺序排列的结果。"""
    requested = list(metrics or RAG_JUDGE_METRICS)
    unknown = [metric for metric in requested if metric not in RAG_JUDGE_METRICS]
    if unknown:
        raise ValueError(f"unknown rag judge metrics: {unknown}")

    resolved_prompt_version = resolve_prompt_version(prompt_version)
    resolved_schema_version = schema_version or judge_schema_version(resolved_prompt_version)
    contexts = _contexts_from_trace(trace)
    gold_answer = _gold_answer_of(item)
    factory: AgentFactory = agent_factory or (
        lambda metric: RagJudgeAgent(
            metric,
            prompt_version=resolved_prompt_version,
            credentials=credential_service,
        )
    )
    effective_cache: EvalCachePort | None = None
    if use_cache and settings.RAG_JUDGE_CACHE_ENABLED:
        effective_cache = cache or default_eval_cache()
    cache_ttl = max(0, int(settings.RAG_JUDGE_CACHE_TTL_SECONDS))

    outcomes: list[JudgeOutcome] = []
    for metric in RAG_JUDGE_METRICS:
        if metric not in requested:
            continue

        reason = _skip_reason(metric, trace=trace, contexts=contexts, gold_answer=gold_answer)
        if reason is not None:
            skipped = _skipped(
                metric,
                reason,
                prompt_version=resolved_prompt_version,
            )
            outcomes.append(skipped)
            if resolved_schema_version == JUDGE_SCHEMA_V3 and metric == "faithfulness":
                outcomes.append(_strict_from_outcome(skipped))
            continue

        agent = factory(metric)
        agent_schema_version = getattr(agent, "schema_version", resolved_schema_version)
        run_v3 = agent_schema_version == JUDGE_SCHEMA_V3
        judge_config = _judge_config(agent, model=None)
        payload = _payload(metric, trace=trace, contexts=contexts, gold_answer=gold_answer)

        cache_key: str | None = None
        if effective_cache is not None:
            resolved_model, resolved_base_url = await resolve_judge_model_identity(
                session,
                user_id=trace.user_id,
                agent=agent,
            )
            cache_key = build_judge_cache_key(
                user_id=trace.user_id,
                metric=metric,
                prompt_version=getattr(agent, "prompt_version", resolved_prompt_version),
                prompt_sha256=getattr(agent, "prompt_sha256", ""),
                schema_version=agent_schema_version,
                quote_validator_sha256=getattr(agent, "quote_validator_sha256", None),
                model=resolved_model,
                base_url=resolved_base_url,
                temperature=float(getattr(agent.config, "temperature", 0.0)),
                max_tokens=int(getattr(agent.config, "max_tokens", 0)),
                payload=payload,
            )
            cached_raw = await effective_cache.get(cache_key)
            restored = deserialize_cached_outcomes(cached_raw)
            if restored:
                outcomes.extend(restored)
                logger.debug(
                    "rag judge cache hit trace={} metric={} model={}",
                    trace.id,
                    metric,
                    resolved_model,
                )
                continue

        started = time.perf_counter()
        try:
            result = await agent.judge(
                payload,
                session=session,
                scope=f"rag_judge:{trace.id}:{metric}",
                user_id=trace.user_id,
                task_id=trace.task_id,
            )
        except (LLMCredentialNotConfiguredError, LLMCredentialInvalidError) as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            failed = JudgeOutcome(
                metric_name=metric,
                metric_version=agent.metric_version,
                status="failed",
                error_type=type(exc).__name__,
                details={
                    "failure_kind": "credential",
                    "agent_error_type": type(exc).__name__,
                },
                judge_config=judge_config,
                latency_ms=latency_ms,
                error_message=str(exc)[:2000],
            )
            outcomes.append(failed)
            if run_v3 and metric == "faithfulness":
                outcomes.append(_strict_from_outcome(failed))
            logger.warning(
                "rag judge credential failed trace={} metric={} error={}",
                trace.id,
                metric,
                type(exc).__name__,
            )
            continue
        except Exception as exc:  # noqa: BLE001 - 未知执行异常不得冒泡为 500
            latency_ms = int((time.perf_counter() - started) * 1000)
            failed = JudgeOutcome(
                metric_name=metric,
                metric_version=agent.metric_version,
                status="failed",
                error_type=type(exc).__name__,
                details={
                    "failure_kind": "unknown",
                    "agent_error_type": type(exc).__name__,
                },
                judge_config=judge_config,
                latency_ms=latency_ms,
                error_message=str(exc)[:2000],
            )
            outcomes.append(failed)
            if run_v3 and metric == "faithfulness":
                outcomes.append(_strict_from_outcome(failed))
            logger.opt(exception=exc).warning(
                "rag judge unexpected failure trace={} metric={}", trace.id, metric
            )
            continue

        latency_ms = int((time.perf_counter() - started) * 1000)
        raw_output, raw_truncated = _truncate_raw(result.raw_text)
        model = str(result.metadata.get("model") or "") or None
        config = {**judge_config, "model": model} if model else judge_config

        if not result.success or result.data is None:
            error_type = getattr(result, "error_type", None)
            if run_v3:
                status, invalid_reason, failure_kind = _failure_fields(error_type)
            else:
                status, invalid_reason, failure_kind = "failed", None, "execution"
            original_raw, original_truncated = _truncate_raw(
                getattr(result, "original_raw_text", None)
            )
            failed = JudgeOutcome(
                metric_name=metric,
                metric_version=agent.metric_version,
                status=status,
                invalid_reason=invalid_reason,
                error_type=error_type,
                details={
                    "errors": list(result.errors),
                    "failure_kind": failure_kind,
                    "agent_error_type": error_type,
                    "original_raw_output": original_raw,
                    "original_raw_truncated": original_truncated,
                    **_usage_details(result),
                    **_agent_contract_details(agent),
                },
                judge_config=config,
                raw_output=raw_output,
                raw_truncated=raw_truncated,
                latency_ms=latency_ms,
                error_message=("; ".join(result.errors) or "judge failed")[:2000],
            )
            outcomes.append(failed)
            if run_v3 and metric == "faithfulness":
                outcomes.append(_strict_from_outcome(failed))
            logger.warning(
                "rag judge failed trace={} metric={} error={}",
                trace.id,
                metric,
                result.errors[:1],
            )
            continue

        data = dict(result.data)
        if metric == "faithfulness":
            if run_v3:
                coverage, strict = _faithfulness_score_v3(data, contexts=contexts)
                coverage_outcome = _v3_outcome(
                    metric_name=metric,
                    metric_version=agent.metric_version,
                    result=coverage,
                    judge_config=config,
                    raw_output=raw_output,
                    raw_truncated=raw_truncated,
                    latency_ms=latency_ms,
                    usage={
                        **_usage_details(result),
                        **_agent_contract_details(agent),
                    },
                )
                strict_outcome = _v3_outcome(
                    metric_name=FAITHFULNESS_STRICT_METRIC,
                    metric_version=metric_version_for_prompt(
                        FAITHFULNESS_STRICT_METRIC, resolved_prompt_version
                    ),
                    result=strict,
                    judge_config=config,
                    raw_output=None,
                    raw_truncated=False,
                    latency_ms=0,
                    usage=_agent_contract_details(agent),
                )
                outcomes.append(coverage_outcome)
                outcomes.append(strict_outcome)
                if (
                    effective_cache is not None
                    and cache_key is not None
                    and coverage_outcome.status == "evaluated"
                ):
                    await effective_cache.set(
                        cache_key,
                        serialize_cached_outcomes([coverage_outcome, strict_outcome]),
                        ttl_seconds=cache_ttl,
                    )
                continue

            score, details, skipped_reason = _faithfulness_score(
                data,
                contexts=contexts,
                schema_version=agent_schema_version,
            )
            if skipped_reason is not None:
                outcomes.append(
                    JudgeOutcome(
                        metric_name=metric,
                        metric_version=agent.metric_version,
                        status="skipped",
                        skipped_reason=skipped_reason,
                        details={**details, **_usage_details(result)},
                        judge_config=config,
                        raw_output=raw_output,
                        raw_truncated=raw_truncated,
                        latency_ms=latency_ms,
                    )
                )
                continue
            faith_outcome = JudgeOutcome(
                metric_name=metric,
                metric_version=agent.metric_version,
                status="evaluated",
                score=score,
                details={**details, **_usage_details(result)},
                judge_config=config,
                raw_output=raw_output,
                raw_truncated=raw_truncated,
                latency_ms=latency_ms,
            )
            outcomes.append(faith_outcome)
            if effective_cache is not None and cache_key is not None:
                await effective_cache.set(
                    cache_key,
                    serialize_cached_outcomes([faith_outcome]),
                    ttl_seconds=cache_ttl,
                )
            continue

        score_value = data.get("score")
        score = float(score_value) if isinstance(score_value, (int, float)) else None
        if score is None or not math.isfinite(score) or score < 0 or score > 1:
            if run_v3:
                status, invalid_reason, failure_kind = (
                    "invalid",
                    "contract_violation",
                    "contract",
                )
            else:
                status, invalid_reason, failure_kind = "failed", None, "execution"
            outcomes.append(
                JudgeOutcome(
                    metric_name=metric,
                    metric_version=agent.metric_version,
                    status=status,
                    invalid_reason=invalid_reason,
                    details={
                        "invalid_score": score_value,
                        "failure_kind": failure_kind,
                        **_usage_details(result),
                    },
                    judge_config=config,
                    raw_output=raw_output,
                    raw_truncated=raw_truncated,
                    latency_ms=latency_ms,
                    error_message="invalid score (must be finite and within [0, 1])",
                )
            )
            continue

        metric_outcome = JudgeOutcome(
            metric_name=metric,
            metric_version=agent.metric_version,
            status="evaluated",
            score=round(score, 6),
            details={
                key: value
                for key, value in data.items()
                if key in ("reason", "missing_points", "wrong_facts")
            }
            | _usage_details(result)
            | _agent_contract_details(agent),
            judge_config=config,
            raw_output=raw_output,
            raw_truncated=raw_truncated,
            latency_ms=latency_ms,
        )
        outcomes.append(metric_outcome)
        if effective_cache is not None and cache_key is not None:
            await effective_cache.set(
                cache_key,
                serialize_cached_outcomes([metric_outcome]),
                ttl_seconds=cache_ttl,
            )

    return outcomes


__all__ = ["judge_trace"]
