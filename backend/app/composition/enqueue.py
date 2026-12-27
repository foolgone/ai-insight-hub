"""Celery 入队适配器（组合根）。

业务 service 只负责「建任务行 + 改状态」，**不持有 Celery 任务对象**；
真正的 ``.delay()`` 由这里执行。这样 ``app.tasks`` 成为纯叶子，
``services → tasks`` 的反向依赖（5 个函数内循环 import）彻底消失。
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.task_events import publish_task_event
from app.core.time import now_utc_naive

__all__ = [
    "commit_and_dispatch",
    "enqueue_clean",
    "enqueue_evaluation",
    "enqueue_extract",
    "enqueue_insight",
    "enqueue_rag_evaluation",
    "enqueue_report",
    "enqueue_structure",
]


async def commit_and_dispatch(
    session: AsyncSession,
    task: Any,
    enqueue_fn: Callable[[str], str],
    *,
    dispatch_id: str | None = None,
    extra_targets: tuple[Any, ...] = (),
) -> Any:
    """先提交事务再入队 Celery，避免 Worker 抢跑读不到未提交的 Task（P0-4）。

    若 Broker 入队失败，将 Task（以及关联的 Report 等）状态回写为 failed 并持久化，
    防止记录永久卡死在 pending / generating。
    """
    target_id = dispatch_id or str(task.id)
    await session.commit()
    try:
        celery_id = enqueue_fn(target_id)
    except Exception as exc:  # noqa: BLE001 - Broker 异常需落库失败状态后再透传
        error_msg = f"enqueue_failed: {type(exc).__name__}: {exc}"[:1000]
        now = now_utc_naive()
        if hasattr(task, "mark_failed"):
            task.mark_failed(error_msg, completed_at=now)
        else:
            task.status = "failed"
            task.error_message = error_msg
        for extra in extra_targets:
            if hasattr(extra, "mark_failed"):
                extra.mark_failed(error_msg, completed_at=now)
            else:
                if hasattr(extra, "status"):
                    extra.status = "failed"
                if hasattr(extra, "error_message"):
                    extra.error_message = error_msg
        await session.commit()
        raise
    task.celery_task_id = celery_id
    await session.commit()
    await session.refresh(task)
    for extra in extra_targets:
        await session.refresh(extra)
    await publish_task_event(str(task.id))
    return task


def enqueue_clean(task_id: str) -> str:
    from app.tasks.cleaning import clean_datasource

    return str(clean_datasource.delay(task_id).id)


def enqueue_evaluation(task_id: str) -> str:
    from app.tasks.evaluation import evaluate_datasource

    return str(evaluate_datasource.delay(task_id).id)


def enqueue_extract(task_id: str) -> str:
    from app.tasks.knowledge import extract_knowledge_task

    return str(extract_knowledge_task.delay(task_id).id)


def enqueue_insight(task_id: str) -> str:
    from app.tasks.insight import analyze_insights_task

    return str(analyze_insights_task.delay(task_id).id)


def enqueue_report(report_id: str) -> str:
    from app.tasks.report import generate_report_task

    return str(generate_report_task.delay(report_id).id)


def enqueue_rag_evaluation(run_id: str) -> str:
    """批量评测任务（按 Run 入队，重投递由 advisory lock + 唯一键兜底）。"""
    from app.tasks.rag_evaluation import rag_evaluation

    return str(rag_evaluation.delay(run_id).id)


def enqueue_structure(task_id: str) -> str:
    """切分任务（转写之后的第二步，可单独重试）。"""
    from app.tasks.structure import structure_raw

    return str(structure_raw.delay(task_id).id)
