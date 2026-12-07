"""组合 SpanRecorder：并行分发至本地 DB Recorder 与可选 OTLP Exporter，故障互不传染。"""
from __future__ import annotations

from collections.abc import Sequence

from loguru import logger

from app.core.tracing import SpanData
from app.ports.tracing import SpanRecorderPort


class CompositeSpanRecorder:
    """多端扇出 Span 记录器（单个接收方异常静默隔离）。"""

    def __init__(self, recorders: Sequence[SpanRecorderPort]) -> None:
        self._recorders = list(recorders)

    async def record_span(self, span: SpanData) -> None:
        for recorder in self._recorders:
            try:
                await recorder.record_span(span)
            except Exception as exc:  # noqa: BLE001
                logger.warning("composite span record failed: {}", exc)

    async def flush(self) -> None:
        for recorder in self._recorders:
            try:
                await recorder.flush()
            except Exception as exc:  # noqa: BLE001
                logger.warning("composite span flush failed: {}", exc)


__all__ = ["CompositeSpanRecorder"]
