"""全链路追踪组合根（Phase 3A）：装配 SpanRecorderPort 并注册至 core 持有者。"""
from __future__ import annotations

from app.core.config import settings
from app.core.tracing import get_default_span_recorder, set_default_span_recorder
from app.ports.tracing import SpanRecorderPort
from app.services.tracing import CompositeSpanRecorder, DbSpanRecorder, OtlpSpanExporter


def configure_tracing(*, force: bool = False) -> SpanRecorderPort | None:
    """初始化并注册默认 SpanRecorder；``OBSERVABILITY_ENABLED=false`` 时返回 None。"""
    if not settings.OBSERVABILITY_ENABLED:
        set_default_span_recorder(None)
        return None
    existing = get_default_span_recorder()
    if existing is not None and not force:
        return existing

    recorders: list[SpanRecorderPort] = [DbSpanRecorder()]
    otlp = OtlpSpanExporter()
    if otlp.enabled:
        recorders.append(otlp)

    recorder: SpanRecorderPort = (
        recorders[0] if len(recorders) == 1 else CompositeSpanRecorder(recorders)
    )
    set_default_span_recorder(recorder)
    return recorder


async def shutdown_tracing() -> None:
    """停机时刷写并重置默认 SpanRecorder。"""
    recorder = get_default_span_recorder()
    if recorder is not None:
        flush_fn = getattr(recorder, "flush", None)
        if callable(flush_fn):
            await flush_fn()
    set_default_span_recorder(None)


__all__ = ["configure_tracing", "shutdown_tracing"]
