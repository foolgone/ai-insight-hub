"""报告生成 Celery 任务（B-509）。"""
from __future__ import annotations

from typing import Any

from app.core.celery import celery_app
from app.core.async_task import run_task
from app.tasks._tracing import run_traced_task


@celery_app.task(name="tasks.generate_report")
def generate_report_task(report_id: str) -> dict[str, Any]:
    from app.services.report_service import run_report_task

    return run_task(
        run_traced_task(
            task_name="tasks.generate_report",
            target_id=report_id,
            owner_kind="report",
            coro_factory=lambda: run_report_task(report_id),
        )
    )


__all__ = ["generate_report_task"]
