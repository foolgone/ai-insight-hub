"""Phase 2-A（P2-2 / P2-3）检索 CTE、双检锁、分页 tie-breaker 与修复模型透传单元测试。"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock

import pytest
from pydantic import BaseModel

from app.agents.structured_output import parse_with_repair
from app.core.llm import LLMResponse, LLMUsage
from app.core.pagination import PaginationParams
from app.models.task import Task
from app.repositories import knowledge_base as kb_repo
from app.repositories import pagination as pagination_repo
from app.services import embedding_service
from app.utils.retry import RetryConfig


class _SampleSchema(BaseModel):
    answer: str


@pytest.mark.asyncio
async def test_p2_3_hybrid_search_uses_two_stage_cte():
    captured: dict[str, str] = {}

    class _FakeResult:
        def all(self):
            return []

    async def fake_execute(stmt):
        captured["sql"] = str(stmt)
        return _FakeResult()

    session = AsyncMock()
    session.execute = fake_execute
    await kb_repo.search(
        session,
        uuid.uuid4(),
        query="退款",
        query_vector=[0.1, 0.2, 0.3],
        limit=5,
    )
    sql = captured["sql"]
    assert "vec_candidates" in sql
    assert "trgm_candidates" in sql
    assert "hybrid_candidates" in sql


def test_p2_3_embedding_model_lock_exists_and_reset_works():
    assert hasattr(embedding_service, "_model_lock")
    embedding_service.reset_model_cache()
    assert embedding_service._model is None


@pytest.mark.asyncio
async def test_p2_3_parse_with_repair_forwards_model_and_retries():
    calls: list[dict] = []

    class _FlakyLLM:
        async def chat(self, messages, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                raise RuntimeError("transient network error")
            return LLMResponse(
                content='{"answer": "repaired"}',
                model=kwargs.get("model", "default"),
                usage=LLMUsage(input_tokens=10, output_tokens=5),
                latency_ms=12,
            )

    # 给 transient 异常打 retryable=True 以验证 async_retry 生效
    class _RetryableLLM(_FlakyLLM):
        async def chat(self, messages, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                err = RuntimeError("transient")
                err.retryable = True  # type: ignore[attr-defined]
                raise err
            return LLMResponse(
                content='{"answer": "repaired"}',
                model=kwargs.get("model", "default"),
                usage=LLMUsage(input_tokens=10, output_tokens=5),
                latency_ms=12,
            )

    parsed = await parse_with_repair(
        text="not-json",
        schema=_SampleSchema,
        llm=_RetryableLLM(),
        model_name="deepseek-degraded",
        retry_config=RetryConfig(max_retries=2, initial_delay=0.0),
    )
    assert parsed.answer == "repaired"
    assert len(calls) == 2
    assert all(c.get("model") == "deepseek-degraded" for c in calls)


@pytest.mark.asyncio
async def test_p2_2_paginate_adds_id_tie_breaker():
    from sqlalchemy import select

    captured: dict[str, str] = {}

    class _Scalars:
        def all(self):
            return []

    class _Result:
        def scalars(self):
            return _Scalars()

    async def fake_execute(stmt):
        captured["sql"] = str(stmt)
        return _Result()

    session = AsyncMock()
    session.scalar = AsyncMock(return_value=0)
    session.execute = fake_execute

    await pagination_repo.paginate(
        session,
        select(Task),
        PaginationParams(page=1, limit=10),
    )
    assert "ORDER BY tasks.id ASC" in captured["sql"]


def test_p2_2_task_orm_constraint_includes_rag_eval():
    constraints = [
        c
        for c in Task.__table__.constraints
        if "task_type_valid" in str(getattr(c, "name", "") or "")
    ]
    assert constraints
    assert "rag_eval" in str(constraints[0].sqltext)
