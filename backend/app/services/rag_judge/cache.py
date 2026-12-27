"""RAG Judge 请求级确定性缓存（Phase 6 Step 1B）。

设计护栏：
1. 缓存键纳入 ``user_id``、真实解析后的 ``model``/``base_url``、``prompt_sha256``、
   ``schema_version``、``quote_validator_sha256``、``temperature``、``max_tokens`` 与完整输入载荷，
   换模型/改 Prompt/换用户均严格隔离，不串缓存。
2. 仅缓存主指标 ``status == "evaluated"`` 的有效结果；``failed``/``invalid``/``skipped`` 绝不落缓存。
3. Redis 异常或 JSON 损坏时静默降级直连 LLM，永不阻断评测主流程。
"""
from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis import get_redis
from app.ports.cache import EvalCachePort
from app.services.credential_service import credential_service
from app.services.rag_judge.models import JudgeOutcome

CACHE_KEY_VERSION = "v1"
CACHE_KEY_PREFIX = f"rag_judge:cache:{CACHE_KEY_VERSION}:"


class RedisEvalCache:
    """基于 Redis 的 ``EvalCachePort`` 实现（故障静默降级）。"""

    async def get(self, key: str) -> dict[str, Any] | None:
        try:
            raw = await get_redis().get(key)
        except Exception as exc:  # noqa: BLE001 - 缓存读失败不得阻断评测
            logger.debug("rag judge cache get skipped key={} err={}", key[:36], type(exc).__name__)
            return None
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            logger.warning("rag judge cache invalid json key={}", key[:36])
            return None
        return data if isinstance(data, dict) else None

    async def set(self, key: str, value: dict[str, Any], *, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            return
        try:
            encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            await get_redis().setex(key, ttl_seconds, encoded)
        except Exception as exc:  # noqa: BLE001 - 缓存写失败不得阻断评测
            logger.debug("rag judge cache set skipped key={} err={}", key[:36], type(exc).__name__)


_default_cache: EvalCachePort | None = None


def default_eval_cache() -> EvalCachePort:
    """返回默认 Redis 评测缓存实例。"""
    global _default_cache
    if _default_cache is None:
        _default_cache = RedisEvalCache()
    return _default_cache


async def resolve_judge_model_identity(
    session: AsyncSession | None,
    *,
    user_id: uuid.UUID | None,
    agent: Any,
) -> tuple[str, str]:
    """解析当前 Judge 实际使用的 ``(model, base_url)``，避免跨模型/跨代理串缓存。

    只读数据库非敏感元字段，不解密 API Key。
    """
    agent_cfg = getattr(agent, "config", None)
    fallback_model = (
        str(getattr(agent_cfg, "model", "") or "").strip() or settings.DEFAULT_LLM_MODEL
    )
    if session is None or user_id is None:
        return fallback_model, ""
    try:
        cred = await credential_service.get_credential(session, user_id)
    except Exception as exc:  # noqa: BLE001 - 查凭据元信息失败时退回默认模型名
        logger.debug("rag judge cache model resolve fallback err={}", type(exc).__name__)
        return fallback_model, ""
    if cred is None or cred.status != "active":
        return fallback_model, ""
    model = (cred.model or "").strip() or fallback_model
    base_url = (cred.base_url or "").strip().rstrip("/")
    return model, base_url


def build_judge_cache_key(
    *,
    user_id: uuid.UUID | None,
    metric: str,
    prompt_version: str,
    prompt_sha256: str,
    schema_version: str,
    quote_validator_sha256: str | None,
    model: str,
    base_url: str,
    temperature: float,
    max_tokens: int,
    payload: Mapping[str, Any],
) -> str:
    """生成规范化 SHA-256 缓存键。"""
    fingerprint = {
        "v": CACHE_KEY_VERSION,
        "user_id": str(user_id) if user_id is not None else "",
        "metric": metric,
        "prompt_version": prompt_version,
        "prompt_sha256": prompt_sha256,
        "schema_version": schema_version,
        "quote_validator_sha256": quote_validator_sha256 or "",
        "model": model,
        "base_url": base_url,
        "temperature": round(float(temperature), 4),
        "max_tokens": int(max_tokens),
        "payload": payload,
    }
    canonical = json.dumps(fingerprint, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"{CACHE_KEY_PREFIX}{digest}"


def _serialize_outcome(outcome: JudgeOutcome) -> dict[str, Any]:
    return {
        "metric_name": outcome.metric_name,
        "metric_version": outcome.metric_version,
        "status": outcome.status,
        "score": outcome.score,
        "skipped_reason": outcome.skipped_reason,
        "invalid_reason": outcome.invalid_reason,
        "error_type": outcome.error_type,
        "details": dict(outcome.details or {}),
        "judge_config": dict(outcome.judge_config or {}),
        "raw_output": outcome.raw_output,
        "raw_truncated": bool(outcome.raw_truncated),
        "error_message": outcome.error_message,
    }


def serialize_cached_outcomes(outcomes: Sequence[JudgeOutcome]) -> dict[str, Any]:
    """序列化同一指标（含派生 strict 指标）的有效评测输出。"""
    return {
        "v": CACHE_KEY_VERSION,
        "outcomes": [_serialize_outcome(item) for item in outcomes],
    }


def deserialize_cached_outcomes(raw: Mapping[str, Any] | None) -> list[JudgeOutcome] | None:
    """反序列化缓存命中结果，并标注 ``cache_hit=True``、0 耗时与 0 成本。"""
    if not isinstance(raw, Mapping):
        return None
    items = raw.get("outcomes")
    if not isinstance(items, list) or not items:
        return None
    restored: list[JudgeOutcome] = []
    for entry in items:
        if not isinstance(entry, Mapping):
            return None
        metric_name = entry.get("metric_name")
        metric_version = entry.get("metric_version")
        status = entry.get("status")
        if (
            not isinstance(metric_name, str)
            or not isinstance(metric_version, str)
            or status not in ("evaluated", "skipped", "invalid", "failed")
        ):
            return None
        raw_details = entry.get("details")
        details = dict(raw_details) if isinstance(raw_details, Mapping) else {}
        details["cache_hit"] = True
        details["token_usage"] = {}
        details["cost"] = "0"
        raw_cfg = entry.get("judge_config")
        judge_config = dict(raw_cfg) if isinstance(raw_cfg, Mapping) else {}
        score_val = entry.get("score")
        score = float(score_val) if isinstance(score_val, (int, float)) else None
        restored.append(
            JudgeOutcome(
                metric_name=metric_name,
                metric_version=metric_version,
                status=status,
                score=score,
                skipped_reason=(
                    str(entry["skipped_reason"])
                    if entry.get("skipped_reason") is not None
                    else None
                ),
                invalid_reason=(
                    str(entry["invalid_reason"])
                    if entry.get("invalid_reason") is not None
                    else None
                ),
                error_type=(
                    str(entry["error_type"]) if entry.get("error_type") is not None else None
                ),
                details=details,
                judge_config=judge_config,
                raw_output=(
                    str(entry["raw_output"]) if entry.get("raw_output") is not None else None
                ),
                raw_truncated=bool(entry.get("raw_truncated", False)),
                latency_ms=0,
                error_message=(
                    str(entry["error_message"]) if entry.get("error_message") is not None else None
                ),
            )
        )
    return restored


__all__ = [
    "CACHE_KEY_PREFIX",
    "CACHE_KEY_VERSION",
    "RedisEvalCache",
    "build_judge_cache_key",
    "default_eval_cache",
    "deserialize_cached_outcomes",
    "resolve_judge_model_identity",
    "serialize_cached_outcomes",
]
