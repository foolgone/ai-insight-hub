"""可观测链路追踪端口（Phase 3A）。"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.core.tracing import SpanData


@runtime_checkable
class SpanRecorderPort(Protocol):
    """Agent / RAG Span 记录抽象接口（实现位于 ``app.services.tracing``）。"""

    async def record_span(self, span: SpanData) -> None:
        """异步记录单条 Span（实现方必须保证异常不向外抛出）。"""

    async def flush(self) -> None:
        """刷写缓冲区或队列中的待发送 Span。"""


__all__ = ["SpanRecorderPort"]
