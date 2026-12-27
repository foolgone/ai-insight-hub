"""RAG Judge 请求级确定性缓存单元测试（Phase 6 Step 1B）。"""
from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.config import settings
from app.models import QaDatasetItem, RagEvaluationResult, RagEvaluationRun, RagTrace
from app.schemas.agents.rag_judge import JUDGE_SCHEMA_V3
from app.services import rag_evaluation_service as eval_service
from app.services.rag_judge import cache as judge_cache_mod
from app.services.rag_judge.cache import (
    RedisEvalCache,
    build_judge_cache_key,
    deserialize_cached_outcomes,
)
from app.services.rag_judge.runner import judge_trace


class _InMemoryEvalCache:
    def __init__(self) -> None:
        self.store: dict[str, dict[str, Any]] = {}
        self.set_calls: list[tuple[str, int]] = []

    async def get(self, key: str) -> dict[str, Any] | None:
        return self.store.get(key)

    async def set(self, key: str, value: dict[str, Any], *, ttl_seconds: int) -> None:
        self.store[key] = value
        self.set_calls.append((key, ttl_seconds))


class _FakeJudgeAgent:
    def __init__(
        self,
        metric: str,
        *,
        result: Any = None,
        exc: Exception | None = None,
        model: str = "deepseek-chat",
        prompt_sha256: str = "sha-v125",
        schema_version: str = JUDGE_SCHEMA_V3,
        prompt_version: str = "v1.2.5",
        calls: list[str] | None = None,
    ) -> None:
        self.metric = metric
        self.prompt_version = prompt_version
        self.schema_version = schema_version
        self.rubric_version = prompt_version
        self.prompt_sha256 = prompt_sha256
        self.metric_version = f"v3:{prompt_version}"
        self.quote_validator_sha256 = "qv-sha" if metric == "faithfulness" else None
        self.contract_repair_version = prompt_version if metric == "faithfulness" else None
        self.contract_report = None
        self.config = SimpleNamespace(
            name=f"rag_judge_{metric}",
            version=prompt_version,
            model=model,
            temperature=0.0,
            max_tokens=8192,
        )
        self._result = result
        self._exc = exc
        self._calls = calls if calls is not None else []

    async def judge(self, payload: dict[str, Any], **kwargs: Any) -> Any:
        del payload, kwargs
        self._calls.append(self.metric)
        if self._exc is not None:
            raise self._exc
        return self._result


def _trace(*, user_id: uuid.UUID | None = None, answer: str = "7天内可无理由退货") -> RagTrace:
    return RagTrace(
        id=uuid.uuid4(),
        user_id=user_id or uuid.uuid4(),
        query="退货政策是什么？",
        answer=answer,
        adapter="http_target",
        mode="query",
        status="success",
        context_source="external_http",
        retrieved_contexts=[{"content": "订单签收后 7 天内可申请无理由退货。"}],
    )


def _item(gold_answer: str = "7天无理由退货") -> QaDatasetItem:
    return QaDatasetItem(
        id=uuid.uuid4(),
        version_id=uuid.uuid4(),
        query="退货政策是什么？",
        gold_answer=gold_answer,
    )


def _ok_result(data: dict[str, Any], *, model: str = "deepseek-chat") -> Any:
    return SimpleNamespace(
        success=True,
        data=data,
        raw_text='{"ok": true}',
        errors=[],
        error_type=None,
        metadata={"model": model},
        token_usage={"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160},
        cost=Decimal("0.0012"),
    )


def _v3_faithfulness_data() -> dict[str, Any]:
    return {
        "claims": [
            {
                "claim_id": "c1",
                "claim": "7天内可无理由退货",
                "claim_type": "factual_claim",
                "claim_subtype": "policy",
                "support_status": "supported",
                "is_contradictory": False,
                "evidence_refs": [{"context_id": "C1", "quote": "订单签收后 7 天内可申请无理由退货。"}],
                "reason": "原文明确支持",
            }
        ]
    }


@pytest.mark.asyncio
async def test_judge_cache_hits_and_preserves_v3_faithfulness_and_strict() -> None:
    cache = _InMemoryEvalCache()
    calls: list[str] = []
    trace = _trace()
    item = _item()

    def factory(metric: str) -> Any:
        data = (
            _v3_faithfulness_data() if metric == "faithfulness" else {"score": 0.92, "reason": "准确"}
        )
        return _FakeJudgeAgent(metric, result=_ok_result(data), calls=calls)

    first = await judge_trace(
        None,
        trace=trace,
        item=item,
        metrics=["faithfulness", "answer_correctness"],
        agent_factory=factory,
        prompt_version="v1.2.5",
        use_cache=True,
        cache=cache,
    )
    assert calls == ["faithfulness", "answer_correctness"]
    assert [row.metric_name for row in first] == [
        "faithfulness",
        "faithfulness_strict",
        "answer_correctness",
    ]
    assert first[0].status == "evaluated"
    assert not first[0].details.get("cache_hit")
    assert len(cache.store) == 2

    second = await judge_trace(
        None,
        trace=trace,
        item=item,
        metrics=["faithfulness", "answer_correctness"],
        agent_factory=factory,
        prompt_version="v1.2.5",
        use_cache=True,
        cache=cache,
    )
    # 第二次全部命中缓存，不触发任何新 LLM 调用
    assert calls == ["faithfulness", "answer_correctness"]
    assert [row.metric_name for row in second] == [
        "faithfulness",
        "faithfulness_strict",
        "answer_correctness",
    ]
    assert second[0].score == first[0].score
    assert second[1].score == first[1].score
    assert second[2].score == pytest.approx(0.92)
    for row in second:
        assert row.latency_ms == 0
        assert row.details["cache_hit"] is True
        assert row.details["cost"] == "0"
        assert row.details["token_usage"] == {}


@pytest.mark.asyncio
async def test_judge_cache_bypassed_when_disabled_per_call_or_globally(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache = _InMemoryEvalCache()
    calls: list[str] = []
    trace = _trace()
    item = _item()

    def factory(metric: str) -> Any:
        return _FakeJudgeAgent(
            metric,
            result=_ok_result({"score": 0.88, "reason": "ok"}),
            calls=calls,
        )

    await judge_trace(
        None,
        trace=trace,
        item=item,
        metrics=["answer_correctness"],
        agent_factory=factory,
        prompt_version="v1.2.5",
        use_cache=True,
        cache=cache,
    )
    assert len(calls) == 1

    # 单次调用显式关闭缓存 → 穿透调用
    await judge_trace(
        None,
        trace=trace,
        item=item,
        metrics=["answer_correctness"],
        agent_factory=factory,
        prompt_version="v1.2.5",
        use_cache=False,
        cache=cache,
    )
    assert len(calls) == 2

    # 全局配置关闭 → 穿透调用
    monkeypatch.setattr(settings, "RAG_JUDGE_CACHE_ENABLED", False)
    await judge_trace(
        None,
        trace=trace,
        item=item,
        metrics=["answer_correctness"],
        agent_factory=factory,
        prompt_version="v1.2.5",
        use_cache=True,
        cache=cache,
    )
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_judge_cache_isolates_user_model_and_prompt() -> None:
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()
    base_kwargs = dict(
        user_id=user_a,
        metric="answer_correctness",
        prompt_version="v1.2.5",
        prompt_sha256="sha-1",
        schema_version="v3",
        quote_validator_sha256=None,
        model="deepseek-chat",
        base_url="https://api.deepseek.com",
        temperature=0.0,
        max_tokens=8192,
        payload={"query": "q", "answer": "a", "gold_answer": "g"},
    )
    k0 = build_judge_cache_key(**base_kwargs)
    assert k0 != build_judge_cache_key(**{**base_kwargs, "user_id": user_b})
    assert k0 != build_judge_cache_key(**{**base_kwargs, "model": "gpt-4o-mini"})
    assert k0 != build_judge_cache_key(**{**base_kwargs, "base_url": "https://proxy.example.com"})
    assert k0 != build_judge_cache_key(**{**base_kwargs, "prompt_sha256": "sha-2"})
    assert k0 != build_judge_cache_key(
        **{**base_kwargs, "payload": {"query": "q", "answer": "changed", "gold_answer": "g"}}
    )


@pytest.mark.asyncio
async def test_judge_cache_never_stores_failed_or_invalid_outcomes() -> None:
    cache = _InMemoryEvalCache()
    calls: list[str] = []
    trace = _trace()
    item = _item()

    # 1) failed（异常）不落缓存
    def fail_factory(metric: str) -> Any:
        return _FakeJudgeAgent(metric, exc=RuntimeError("boom"), calls=calls)

    out_fail = await judge_trace(
        None,
        trace=trace,
        item=item,
        metrics=["answer_correctness"],
        agent_factory=fail_factory,
        prompt_version="v1.2.5",
        use_cache=True,
        cache=cache,
    )
    assert out_fail[0].status == "failed"
    assert len(cache.store) == 0

    # 2) invalid（越界分）不落缓存
    def invalid_factory(metric: str) -> Any:
        return _FakeJudgeAgent(
            metric,
            result=_ok_result({"score": 1.8, "reason": "bad"}),
            calls=calls,
        )

    out_invalid = await judge_trace(
        None,
        trace=trace,
        item=item,
        metrics=["answer_correctness"],
        agent_factory=invalid_factory,
        prompt_version="v1.2.5",
        use_cache=True,
        cache=cache,
    )
    assert out_invalid[0].status == "invalid"
    assert len(cache.store) == 0
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_redis_eval_cache_degrades_silently_on_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _BrokenRedis:
        async def get(self, key: str) -> str | None:
            del key
            raise RuntimeError("redis down")

        async def setex(self, key: str, ttl: int, val: str) -> None:
            del key, ttl, val
            raise RuntimeError("redis down")

    monkeypatch.setattr(judge_cache_mod, "get_redis", lambda: _BrokenRedis())
    redis_cache = RedisEvalCache()
    assert await redis_cache.get("k1") is None
    await redis_cache.set("k1", {"outcomes": []}, ttl_seconds=60)
    assert deserialize_cached_outcomes({"outcomes": "bad"}) is None


def test_build_aggregate_counts_judge_cache_hits_without_double_counting_strict() -> None:
    run = RagEvaluationRun(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        dataset_name="测试集",
        dataset_version_id=uuid.uuid4(),
        execution_mode="query",
        adapter="http_target",
        config_snapshot={"use_judge_cache": True},
        total_items=2,
        completed_items=2,
        evaluated_items=2,
        invalid_items=0,
        failed_items=0,
        skipped_items=0,
        unprocessed_items=0,
    )
    item_1 = uuid.uuid4()
    item_2 = uuid.uuid4()
    rows = [
        RagEvaluationResult(
            run_id=run.id,
            dataset_item_id=item_1,
            metric_name="faithfulness",
            metric_version="v3:v1.2.5",
            status="evaluated",
            score=0.9,
            details={"cache_hit": True},
            judge_config={},
        ),
        RagEvaluationResult(
            run_id=run.id,
            dataset_item_id=item_1,
            metric_name="faithfulness_strict",
            metric_version="v3:v1.2.5",
            status="evaluated",
            score=0.9,
            details={"cache_hit": True},
            judge_config={},
        ),
        RagEvaluationResult(
            run_id=run.id,
            dataset_item_id=item_2,
            metric_name="faithfulness",
            metric_version="v3:v1.2.5",
            status="evaluated",
            score=0.8,
            details={},
            judge_config={},
        ),
        RagEvaluationResult(
            run_id=run.id,
            dataset_item_id=item_2,
            metric_name="answer_correctness",
            metric_version="v3:v1.2.5",
            status="evaluated",
            score=0.85,
            details={"cache_hit": True},
            judge_config={},
        ),
    ]
    agg = eval_service.build_aggregate(run, rows, unprocessed_items=0)
    assert agg["judge_cache"] == {
        "enabled": True,
        "hits": 2,
        "misses": 1,
        "hit_rate": round(2 / 3, 4),
    }
