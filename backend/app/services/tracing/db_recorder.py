"""DbSpanRecorder：独立短事务持久化 agent_spans（Phase 3A P0）。

严格隔离主业务会话：
- **绝不**复用调用方传入的 ``AsyncSession``；每次写入自建独立短事务并立即提交；
- 主事务 ``rollback()`` 不会回滚已记录的 ``status='error'`` Span；
- Span 写库失败只记 warn 日志并递增丢弃计数，绝不污染或阻塞主业务。
"""
from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tracing import SpanData
from app.repositories import agent_spans as repo

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class DbSpanRecorder:
    """将 Span 经独立短事务批量/即时写入 PostgreSQL ``agent_spans``。"""

    def __init__(
        self,
        *,
        session_factory: SessionFactory | None = None,
        batch_size: int = 1,
    ) -> None:
        if session_factory is None:
            from app.core.database import SessionLocal

            session_factory = SessionLocal
        self._session_factory: SessionFactory = session_factory
        self._batch_size = max(int(batch_size), 1)
        self._buffer: list[SpanData] = []
        self.dropped_count: int = 0
        self.recorded_count: int = 0

    async def record_span(self, span: SpanData) -> None:
        self._buffer.append(span)
        # 错误 Span、Root Span 或达到批大小时立即通过独立短事务落库
        if (
            span.status != "ok"
            or span.parent_span_id is None
            or len(self._buffer) >= self._batch_size
        ):
            await self.flush()

    async def flush(self) -> None:
        if not self._buffer:
            return
        batch = self._buffer[:]
        self._buffer.clear()
        try:
            async with self._session_factory() as session:
                inserted = await repo.insert_spans_ignore_conflicts(session, batch)
                await session.commit()
                self.recorded_count += inserted
        except Exception as exc:  # noqa: BLE001 - 可观测失败不得影响主业务
            self.dropped_count += len(batch)
            logger.warning(
                "db span recorder flush failed dropped={} error={}",
                len(batch),
                f"{type(exc).__name__}: {exc}",
            )


def noop_session_marker() -> dict[str, Any]:
    return {"independent_tx": True}


__all__ = ["DbSpanRecorder", "SessionFactory"]
