"""Phase 3A 可观测与全链路追踪集成测试（真实 PostgreSQL）。"""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.core.tracing import SpanData, new_span_id, now_utc_naive
from app.models.agent_span import AgentSpan
from app.repositories import agent_spans as repo
from app.services import observability_service
from app.services.tracing import DbSpanRecorder
from tests.factories import UserFactory, persist

pytestmark = pytest.mark.integration


def _make_span(
    *,
    trace_id: uuid.UUID,
    span_id: str | None = None,
    parent_span_id: str | None = None,
    user_id: uuid.UUID | None = None,
    rag_trace_id: uuid.UUID | None = None,
    task_id: uuid.UUID | None = None,
    span_kind: str = "agent",
    name: str = "cleaning.invoke",
    agent_name: str | None = "cleaning",
    status: str = "ok",
    duration_ms: int = 120,
    input_tokens: int = 10,
    output_tokens: int = 5,
    cost_usd: Decimal = Decimal("0.001"),
    offset_seconds: int = 0,
) -> SpanData:
    started = now_utc_naive() + timedelta(seconds=offset_seconds)
    return SpanData(
        trace_id=trace_id,
        span_id=span_id or new_span_id(),
        parent_span_id=parent_span_id,
        task_id=task_id,
        rag_trace_id=rag_trace_id,
        user_id=user_id,
        span_kind=span_kind,
        name=name,
        agent_name=agent_name,
        model="deepseek-chat",
        status=status,
        started_at=started,
        ended_at=started + timedelta(milliseconds=duration_ms),
        duration_ms=duration_ms,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        attributes={"gen_ai.system": "openai_compatible"},
        input_payload='{"query":"hello"}' if status != "ok" else None,
        payload_captured=status != "ok",
    )


async def test_db_span_recorder_survives_business_rollback(db_session: AsyncSession) -> None:
    """P0：主业务事务回滚时，独立短事务写入的 error Span 不丢失且不冲突。"""
    trace_id = uuid.uuid4()
    span_id = new_span_id()
    recorder = DbSpanRecorder(session_factory=SessionLocal)

    try:
        # 在隔离的独立短事务写入 error Span
        err_span = _make_span(
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id=None,
            span_kind="agent",
            status="error",
        )
        await recorder.record_span(err_span)
        # 幂等重复写入相同 (trace_id, span_id) 不抛错也不重复插行
        await recorder.record_span(err_span)

        # 模拟主业务事务失败并回滚
        await db_session.rollback()

        async with SessionLocal() as check_session:
            rows = (
                (
                    await check_session.execute(
                        select(AgentSpan).where(AgentSpan.trace_id == trace_id)
                    )
                )
                .scalars()
                .all()
            )
            assert len(rows) == 1
            assert rows[0].status == "error"
            assert rows[0].span_id == span_id
    finally:
        async with SessionLocal() as cleanup_session:
            await cleanup_session.execute(delete(AgentSpan).where(AgentSpan.trace_id == trace_id))
            await cleanup_session.commit()


async def test_observability_apis_and_ttl_cleanup(
    client, auth_headers, test_user, db_session: AsyncSession
) -> None:
    other_user = UserFactory(password_hash=hash_password("secret123"))
    await persist(db_session, other_user)

    my_trace = uuid.uuid4()
    rag_id = uuid.uuid4()
    task_id = uuid.uuid4()
    other_trace = uuid.uuid4()

    await repo.insert_spans_ignore_conflicts(
        db_session,
        [
            _make_span(
                trace_id=my_trace,
                span_id="root1",
                parent_span_id=None,
                user_id=test_user.id,
                task_id=task_id,
                span_kind="workflow",
                name="rag_evaluation.run",
                agent_name="rag_evaluation",
                duration_ms=2000,
                input_tokens=0,
                output_tokens=0,
                cost_usd=Decimal("0"),
            ),
            _make_span(
                trace_id=my_trace,
                span_id="child_ret",
                parent_span_id="root1",
                user_id=test_user.id,
                rag_trace_id=rag_id,
                task_id=task_id,
                span_kind="retrieval",
                name="rag.query",
                agent_name="rag_query",
                duration_ms=150,
                input_tokens=0,
                output_tokens=0,
                cost_usd=Decimal("0"),
                offset_seconds=1,
            ),
            _make_span(
                trace_id=my_trace,
                span_id="child_judge",
                parent_span_id="child_ret",
                user_id=test_user.id,
                rag_trace_id=rag_id,
                task_id=task_id,
                span_kind="agent",
                name="rag_judge.invoke",
                agent_name="rag_judge",
                status="error",
                duration_ms=420,
                input_tokens=100,
                output_tokens=40,
                cost_usd=Decimal("0.012"),
                offset_seconds=2,
            ),
            _make_span(
                trace_id=other_trace,
                span_id="other_root",
                parent_span_id=None,
                user_id=other_user.id,
                span_kind="agent",
                name="cleaning.invoke",
                agent_name="cleaning",
                duration_ms=300,
            ),
        ],
    )
    await db_session.flush()

    # 1. Overview 默认按 agent 粒度统计且隔离他人的 trace
    ov_resp = await client.get("/api/v1/observability/overview?hours=24", headers=auth_headers)
    assert ov_resp.status_code == 200, ov_resp.text
    ov = ov_resp.json()
    assert ov["latency_scope"] == "agent"
    assert ov["trace_count"] == 1
    assert ov["scoped_calls"] == 1
    assert ov["scoped_errors"] == 1
    assert ov["input_tokens"] == 100
    assert ov["p50_duration_ms"] == pytest.approx(420.0)

    # 2. 两阶段分页 + rag_trace_id 精准定位归属链路
    tr_resp = await client.get(
        f"/api/v1/observability/traces?rag_trace_id={rag_id}", headers=auth_headers
    )
    assert tr_resp.status_code == 200, tr_resp.text
    items = tr_resp.json()["items"]
    assert len(items) == 1
    assert items[0]["trace_id"] == str(my_trace)
    assert items[0]["span_count"] == 3
    assert items[0]["error_count"] == 1
    assert items[0]["has_rag"] is True
    assert items[0]["status"] == "error"

    # 3. Trace 详情含完整 Span 树，且他人 Trace 禁止越权访问
    detail_resp = await client.get(f"/api/v1/observability/traces/{my_trace}", headers=auth_headers)
    assert detail_resp.status_code == 200, detail_resp.text
    detail = detail_resp.json()
    assert detail["span_count"] == 3
    assert len(detail["spans"]) == 3

    forbidden = await client.get(
        f"/api/v1/observability/traces/{other_trace}", headers=auth_headers
    )
    assert forbidden.status_code == 403

    # 4. PG 标准子查询 TTL 分批清理：制造一条 40 天前 Span，清理应仅删这一条
    old_trace = uuid.uuid4()
    old_span = _make_span(
        trace_id=old_trace,
        span_id="old1",
        parent_span_id=None,
        user_id=test_user.id,
        offset_seconds=-40 * 86400,
    )
    await repo.insert_spans_ignore_conflicts(db_session, [old_span])
    # _span_row_values 使用 span.ended_at 写入 created_at，已落在 40 天前
    deleted = await observability_service.cleanup_expired_spans(
        db_session, retention_days=30, batch_size=1
    )
    assert deleted == 1
    assert await repo.get_trace_spans(db_session, old_trace) == []
    assert len(await repo.get_trace_spans(db_session, my_trace)) == 3
