"""Celery 任务全链路 Root Span 包装与清理辅助（Phase 3A）。"""
from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any

from loguru import logger

from app.composition.tracing import configure_tracing
from app.core.tracing import (
    SpanData,
    get_default_span_recorder,
    new_span_id,
    now_utc_naive,
    redact_sensitive,
    trace_scope,
)
from app.services.observability_service import resolve_trace_owner


async def run_traced_task(
    *,
    task_name: str,
    target_id: str,
    coro_factory: Callable[[], Awaitable[dict[str, Any]]],
    owner_kind: str = "task",
) -> dict[str, Any]:
    """为异步任务绑定 ``1 Task = 1 Trace`` Root ``workflow`` Span，并确保 Worker 侧启用追踪。"""
    configure_tracing()
    resolved_task_id, user_id, datasource_id = await resolve_trace_owner(owner_kind, target_id)
    trace_id = uuid.uuid4()
    root_span_id = new_span_id()
    started_at = now_utc_naive()
    started = time.perf_counter()
    status = "ok"
    err_type: str | None = None
    err_message: str | None = None

    try:
        with trace_scope(
            trace_id=trace_id,
            span_id=root_span_id,
            task_id=resolved_task_id,
            user_id=user_id,
            datasource_id=datasource_id,
        ):
            result = await coro_factory()
        if isinstance(result, dict) and result.get("status") == "failed":
            status = "error"
            err_message = (
                str(result.get("error") or result.get("error_message") or "")[:2000] or None
            )
        elif isinstance(result, dict) and result.get("status") == "cancelled":
            status = "cancelled"
        return result
    except Exception as exc:  # noqa: BLE001
        status = "error"
        err_type = type(exc).__name__
        err_message = redact_sensitive(str(exc))[:2000]
        raise
    finally:
        recorder = get_default_span_recorder()
        if recorder is not None:
            try:
                await recorder.record_span(
                    SpanData(
                        trace_id=trace_id,
                        span_id=root_span_id,
                        parent_span_id=None,
                        task_id=resolved_task_id,
                        user_id=user_id,
                        datasource_id=datasource_id,
                        span_kind="workflow",
                        name=task_name,
                        agent_name=task_name.split(".")[-1],
                        status=status,
                        started_at=started_at,
                        ended_at=now_utc_naive(),
                        duration_ms=max(int((time.perf_counter() - started) * 1000), 0),
                        input_tokens=0,
                        output_tokens=0,
                        cost_usd=Decimal("0"),
                        attributes={"task.name": task_name, "task.target_id": target_id},
                        error_type=err_type,
                        error_message=err_message,
                    )
                )
                await recorder.flush()
            except Exception as rec_exc:  # noqa: BLE001
                logger.warning("task root span emit failed task={} err={}", task_name, rec_exc)


__all__ = ["run_traced_task"]
