"""可观测定时维护任务（Phase 3A）。"""
from __future__ import annotations

from typing import Any

from app.core.async_task import run_task
from app.core.celery import celery_app


@celery_app.task(name="tasks.cleanup_agent_spans")
def cleanup_agent_spans() -> dict[str, Any]:
    """按 PG 标准子查询分批清理过期 ``agent_spans`` 行。"""

    async def _run() -> int:
        from app.core.database import SessionLocal, dispose_engine
        from app.services.observability_service import cleanup_expired_spans

        async with SessionLocal() as session:
            deleted = await cleanup_expired_spans(session)
        await dispose_engine()
        return deleted

    return {"deleted": run_task(_run())}


__all__ = ["cleanup_agent_spans"]
