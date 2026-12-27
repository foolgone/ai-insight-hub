"""RAG Judge 数据结构与公共辅助函数（拆分自 rag_judge_service，P2-6）。"""
from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from app.agents.rag_judge_agent import RagJudgeAgent, resolve_prompt_version
from app.application.metrics import RetrievedItem
from app.models import QaDatasetItem, RagTrace
from app.schemas.agents.rag_judge import (
    JUDGE_SCHEMA_V1,
    RagJudgeMetric,
    judge_schema_version,
    metric_version_for_prompt,
)

JudgeStatus = Literal["evaluated", "skipped", "invalid", "failed"]

# 上下文与原始输出上限：避免把超长 Trace 原样塞进 Prompt / 结果
MAX_CONTEXTS = 20
MAX_CONTEXT_CHARS = 6000
MAX_RAW_CHARS = 20000

SUPPORT_STATUSES = {"supported", "unsupported", "insufficient_evidence"}
CLAIM_TYPES = {"factual_claim", "non_factual"}
FACTUAL_SUBTYPES = {"policy", "conflict"}
NON_FACTUAL_SUBTYPES = {"absence", "advice", "meta"}

AgentFactory = Callable[[RagJudgeMetric], RagJudgeAgent]


@dataclass(frozen=True)
class JudgeOutcome:
    """单指标评测结果（3C 落库的输入结构）。"""

    metric_name: str
    metric_version: str
    status: JudgeStatus
    score: float | None = None
    skipped_reason: str | None = None
    invalid_reason: str | None = None
    error_type: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    judge_config: dict[str, Any] = field(default_factory=dict)
    raw_output: str | None = None
    raw_truncated: bool = False
    latency_ms: int = 0
    error_message: str | None = None


def _truncate_raw(text: str | None) -> tuple[str | None, bool]:
    if text is None:
        return None, False
    if len(text) <= MAX_RAW_CHARS:
        return text, False
    return text[:MAX_RAW_CHARS], True


def _contexts_from_trace(trace: RagTrace) -> list[str]:
    contexts: list[str] = []
    for item in trace.retrieved_contexts or []:
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        contexts.append(content[:MAX_CONTEXT_CHARS])
        if len(contexts) >= MAX_CONTEXTS:
            break
    return contexts


def _answer_of(trace: RagTrace) -> str:
    return (trace.answer or "").strip()


def _gold_answer_of(item: QaDatasetItem | None) -> str:
    if item is None:
        return ""
    return (item.gold_answer or "").strip()


FAITHFULNESS_CONTEXT_SOURCES: frozenset[str] = frozenset(
    {"agent_chat", "external_http", "byo_trace"}
)


def _skip_reason(
    metric: RagJudgeMetric,
    *,
    trace: RagTrace,
    contexts: Sequence[str],
    gold_answer: str,
) -> str | None:
    if trace.status != "success":
        return "trace_failed"
    answer = _answer_of(trace)
    if metric == "faithfulness":
        if trace.context_source not in FAITHFULNESS_CONTEXT_SOURCES or not contexts:
            return "context_unavailable"
        if not answer:
            return "answer_missing"
        return None
    if metric == "answer_correctness":
        if not answer:
            return "answer_missing"
        if not gold_answer:
            return "gold_answer_missing"
        return None
    if not answer:
        return "answer_missing"
    return None


def _judge_config(agent: RagJudgeAgent, *, model: str | None) -> dict[str, Any]:
    config = {
        "agent": agent.config.name,
        "model": model,
        "temperature": agent.config.temperature,
        "max_tokens": agent.config.max_tokens,
        "prompt_version": getattr(agent, "prompt_version", agent.config.version),
        "resolved_prompt_version": getattr(agent, "prompt_version", agent.config.version),
        "prompt_sha256": agent.prompt_sha256,
        "schema_version": getattr(agent, "schema_version", JUDGE_SCHEMA_V1),
        "rubric_version": getattr(agent, "rubric_version", agent.config.version),
        "metric_version": agent.metric_version,
    }
    contract_version = getattr(agent, "contract_repair_version", None)
    if contract_version:
        config["contract_repair_version"] = contract_version
        config["quote_validator_sha256"] = getattr(agent, "quote_validator_sha256", None)
    return config


def _usage_details(result: Any) -> dict[str, Any]:
    """Phase 3E：把真实调用的 token/成本随结果带出（details 落库，不改表结构）。"""
    return {
        "token_usage": dict(getattr(result, "token_usage", None) or {}),
        "cost": str(getattr(result, "cost", "") or "0"),
    }


def _agent_contract_details(agent: Any) -> dict[str, Any]:
    """v1.2.3+ Agent contract report; empty for older prompt versions."""
    report = getattr(agent, "contract_report", None)
    if not report:
        return {}
    try:
        encoded = json.dumps(report, ensure_ascii=False)
    except (TypeError, ValueError):
        return {"agent_contract": {"contract_version": "v1.2.3", "error": "unserializable"}}
    if len(encoded) <= 2000:
        return {"agent_contract": report}
    trimmed = json.loads(encoded)
    for key in ("quote_precheck_errors", "mixed_sentence_warnings", "final_errors"):
        items = trimmed.get(key)
        if not isinstance(items, list):
            continue
        trimmed[key] = items[:2]
        for item in trimmed[key]:
            if not isinstance(item, dict):
                continue
            for field_name in ("claim", "quote", "context_excerpt"):
                value = item.get(field_name)
                if isinstance(value, str):
                    item[field_name] = value[:160]
    encoded = json.dumps(trimmed, ensure_ascii=False)
    if len(encoded) > 2000:
        for key in ("quote_precheck_errors", "mixed_sentence_warnings", "final_errors"):
            if isinstance(trimmed.get(key), list):
                trimmed[key] = trimmed[key][:1]
        encoded = json.dumps(trimmed, ensure_ascii=False)
    if len(encoded) > 2000:
        trimmed = {
            "contract_version": trimmed.get("contract_version", "v1.2.3"),
            "truncated": True,
        }
    return {"agent_contract": trimmed}


def _payload(
    metric: RagJudgeMetric,
    *,
    trace: RagTrace,
    contexts: Sequence[str],
    gold_answer: str,
) -> dict[str, Any]:
    base = {"query": trace.query, "answer": trace.answer or ""}
    if metric == "faithfulness":
        return {**base, "contexts": list(contexts)}
    if metric == "answer_correctness":
        return {**base, "gold_answer": gold_answer}
    return base


def _skipped(
    metric: RagJudgeMetric,
    reason: str,
    *,
    model: str | None = None,
    prompt_version: str | None = None,
) -> JudgeOutcome:
    version = resolve_prompt_version(prompt_version)
    schema_version = judge_schema_version(version)
    metric_version = metric_version_for_prompt(metric, version)
    return JudgeOutcome(
        metric_name=metric,
        metric_version=metric_version,
        status="skipped",
        skipped_reason=reason,
        judge_config={
            "agent": f"rag_judge_{metric}",
            "model": model,
            "prompt_version": version,
            "resolved_prompt_version": version,
            "schema_version": schema_version,
            "rubric_version": version,
            "metric_version": metric_version,
        },
    )


def _failure_fields(error_type: str | None) -> tuple[JudgeStatus, str | None, str]:
    if error_type in {"AgentOutputError", "StructuredOutputError"}:
        return "invalid", "contract_violation", "contract"
    if error_type == "AgentInputError":
        return "failed", None, "input_error"
    if error_type == "AgentTimeoutError":
        return "failed", None, "timeout"
    if error_type in {"AgentExecutionError", "AgentDegradedError"}:
        return "failed", None, "execution"
    if error_type in {"LLMCredentialNotConfiguredError", "LLMCredentialInvalidError"}:
        return "failed", None, "credential"
    return "failed", None, "unknown"


def retrieved_items_from_trace(trace: RagTrace) -> list[RetrievedItem]:
    """把 RagTrace.retrieved_contexts 转为指标计算所需的 RetrievedItem 列表。"""
    return [
        RetrievedItem(
            content=str(item.get("content") or ""),
            document_id=item.get("document_id"),
            chunk_id=item.get("chunk_id"),
            rank=item.get("rank") or index,
        )
        for index, item in enumerate(trace.retrieved_contexts or [], start=1)
    ]


__all__ = [
    "AgentFactory",
    "CLAIM_TYPES",
    "FACTUAL_SUBTYPES",
    "JudgeOutcome",
    "JudgeStatus",
    "MAX_CONTEXTS",
    "MAX_CONTEXT_CHARS",
    "MAX_RAW_CHARS",
    "NON_FACTUAL_SUBTYPES",
    "SUPPORT_STATUSES",
    "_agent_contract_details",
    "_answer_of",
    "_contexts_from_trace",
    "_failure_fields",
    "retrieved_items_from_trace",
    "_gold_answer_of",
    "_judge_config",
    "_payload",
    "_skip_reason",
    "_skipped",
    "_truncate_raw",
    "_usage_details",
]
