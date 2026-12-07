"""Phase 3A 可观测与链路追踪单元测试（无外部 DB/网络依赖）。"""
from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import httpx
import pytest

from app.agents.base import AgentConfig, BaseAgent
from app.core.llm import LLMResponse, LLMUsage
from app.core.tracing import (
    SpanData,
    current_trace_context,
    new_span_id,
    now_utc_naive,
    prepare_payload,
    redact_sensitive,
    should_capture_payload,
    trace_scope,
    truncate_utf8,
)
from app.ports.tracing import SpanRecorderPort
from app.services.tracing.composite import CompositeSpanRecorder
from app.services.tracing.db_recorder import DbSpanRecorder
from app.services.tracing.otlp_exporter import OtlpSpanExporter, build_otlp_payload

pytestmark = pytest.mark.unit


class _FakeLLM:
    def __init__(self, *, should_fail: bool = False) -> None:
        self._should_fail = should_fail

    async def chat(self, messages, *, model=None, temperature=0.0, max_tokens=100):  # noqa: ANN001
        if self._should_fail:
            raise RuntimeError("boom with Bearer secret-token-1234567890")
        return LLMResponse(
            content='{"ok": true}',
            model=model or "deepseek-chat",
            usage=LLMUsage(input_tokens=12, output_tokens=8),
            latency_ms=15,
        )


class _DummyAgent(BaseAgent):
    def _init_tools(self) -> None:
        pass

    def _load_prompt(self) -> str:
        return "system"

    def _create_agent(self, input_data):  # noqa: ANN001
        return [{"role": "user", "content": str(input_data.get("text", ""))}]

    def _validate_input(self, input_data) -> None:  # noqa: ANN001
        if not input_data:
            raise ValueError("empty input")

    def _validate_output(self, data):  # noqa: ANN001
        return {"raw": data}


class _MemoryRecorder:
    def __init__(self) -> None:
        self.spans: list[SpanData] = []
        self.flushed = 0

    async def record_span(self, span: SpanData) -> None:
        self.spans.append(span)

    async def flush(self) -> None:
        self.flushed += 1


def _sample_span(*, status: str = "ok", rag_trace_id: uuid.UUID | None = None) -> SpanData:
    now = now_utc_naive()
    return SpanData(
        trace_id=uuid.uuid4(),
        span_id=new_span_id(),
        span_kind="agent",
        name="cleaning.invoke",
        agent_name="cleaning",
        model="deepseek-chat",
        status=status,
        started_at=now,
        ended_at=now + timedelta(milliseconds=120),
        duration_ms=120,
        rag_trace_id=rag_trace_id,
        attributes={"gen_ai.system": "openai_compatible"},
    )


def test_redact_sensitive_and_truncate_utf8() -> None:
    raw = (
        "key=sk-abc1234567890XYZ Bearer tok_abcdef123456 "
        "mobile=13812345678 email=alice@example.com id=110101199001011234"
    )
    redacted = redact_sensitive(raw)
    assert "sk-abc1234567890XYZ" not in redacted
    assert "tok_abcdef123456" not in redacted
    assert "138****5678" in redacted
    assert "a***@example.com" in redacted
    assert "1101**********1234" in redacted

    # 多字节 UTF-8 安全截断不抛异常且标记 truncated=True
    chinese = "客服知识库测试" * 200
    truncated, is_trunc = truncate_utf8(chinese, max_bytes=100)
    assert is_trunc is True
    assert truncated.endswith("...[TRUNCATED]")
    assert len(truncated.encode("utf-8")) <= 100

    # 不采集载荷时直接返回 None
    payload, p_trunc = prepare_payload({"secret": "sk-123456789012345"}, capture=False)
    assert payload is None
    assert p_trunc is False


def test_should_capture_payload_tiered_rules() -> None:
    # RAG / 失败 / 慢调用 100% 留存
    assert should_capture_payload(
        span_kind="retrieval", agent_name="rag_retrieve", status="ok", duration_ms=10
    )
    assert should_capture_payload(
        span_kind="agent", agent_name="rag_judge", status="ok", duration_ms=10
    )
    assert should_capture_payload(
        span_kind="agent", agent_name="cleaning", status="error", duration_ms=10
    )
    assert should_capture_payload(
        span_kind="agent",
        agent_name="cleaning",
        status="ok",
        duration_ms=9000,
        slow_ms=8000,
        sample_rate=0.0,
    )
    # 普通批处理采样率为 0 时不留存
    assert not should_capture_payload(
        span_kind="agent",
        agent_name="cleaning",
        status="ok",
        duration_ms=100,
        slow_ms=8000,
        sample_rate=0.0,
    )


@pytest.mark.asyncio
async def test_base_agent_emits_success_and_error_spans_with_context() -> None:
    recorder = _MemoryRecorder()
    assert isinstance(recorder, SpanRecorderPort)

    trace_id = uuid.uuid4()
    rag_id = uuid.uuid4()
    agent = _DummyAgent(
        AgentConfig(name="rag_judge", max_retries=0),
        llm=_FakeLLM(),
        span_recorder=recorder,
    )
    with trace_scope(trace_id=trace_id, span_id="root0001", rag_trace_id=rag_id):
        assert current_trace_context() is not None
        res = await agent.invoke({"text": "手机 13812345678 咨询退款"}, scope="eval:1")

    assert res.success is True
    assert len(recorder.spans) == 1
    span = recorder.spans[0]
    assert span.trace_id == trace_id
    assert span.parent_span_id == "root0001"
    assert span.rag_trace_id == rag_id
    assert span.status == "ok"
    assert span.payload_captured is True
    assert span.input_payload is not None and "138****5678" in span.input_payload
    assert span.attributes["gen_ai.usage.input_tokens"] == 12

    # 失败路径同样落 error Span 且错误信息脱敏
    fail_recorder = _MemoryRecorder()
    fail_agent = _DummyAgent(
        AgentConfig(name="cleaning", max_retries=0),
        llm=_FakeLLM(should_fail=True),
        span_recorder=fail_recorder,
    )
    fail_res = await fail_agent.invoke({"text": "hello"})
    assert fail_res.success is False
    assert len(fail_recorder.spans) == 1
    err_span = fail_recorder.spans[0]
    assert err_span.status == "error"
    assert err_span.error_type == "RuntimeError"
    assert err_span.error_message and "secret-token" not in err_span.error_message


@pytest.mark.asyncio
async def test_db_span_recorder_degrades_silently_on_db_error() -> None:
    @asynccontextmanager
    async def _broken_factory() -> Any:
        raise ConnectionError("db offline")
        yield  # pragma: no cover

    recorder = DbSpanRecorder(session_factory=_broken_factory)
    await recorder.record_span(_sample_span(status="error"))
    assert recorder.dropped_count == 1
    assert recorder.recorded_count == 0


@pytest.mark.asyncio
async def test_otlp_exporter_bounded_queue_and_disabled_noop() -> None:
    disabled = OtlpSpanExporter(endpoint="")
    assert disabled.enabled is False
    await disabled.record_span(_sample_span())
    assert disabled.queue_size == 0

    sent_payloads: list[dict[str, Any]] = []

    async def _handler(request: httpx.Request) -> httpx.Response:
        import json

        sent_payloads.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"accepted": True})

    exporter = OtlpSpanExporter(
        endpoint="https://otel.example.com/v1/traces",
        headers="Authorization=Bearer test-key",
        max_queue_size=3,
        batch_size=10,
        transport=httpx.MockTransport(_handler),
    )
    rag_id = uuid.uuid4()
    for _ in range(5):
        await exporter.record_span(_sample_span(rag_trace_id=rag_id))
    # 满队列（3 条）直接丢弃多余 2 条
    assert exporter.queue_size == 3
    assert exporter.dropped_count == 2

    await exporter.flush()
    assert exporter.queue_size == 0
    assert exporter.exported_count == 3
    assert len(sent_payloads) == 1
    assert sent_payloads[0]["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["status"]["code"] == 1

    # CompositeRecorder 隔离单个子 Recorder 异常
    class _BrokenRecorder:
        async def record_span(self, span: SpanData) -> None:
            raise RuntimeError("boom")

        async def flush(self) -> None:
            raise RuntimeError("boom")

    ok_rec = _MemoryRecorder()
    comp = CompositeSpanRecorder([_BrokenRecorder(), ok_rec])
    await comp.record_span(_sample_span())
    await comp.flush()
    assert len(ok_rec.spans) == 1
    assert ok_rec.flushed == 1

    built = build_otlp_payload([_sample_span(status="error")], service_name="svc")
    assert built["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["status"]["code"] == 2
