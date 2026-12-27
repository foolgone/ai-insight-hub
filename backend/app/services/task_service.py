"""任务服务（API 设计 §10，5 态状态机）。"""
from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Sequence

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    TaskAlreadyRunningError,
    TaskNotCancellableError,
    TaskNotFoundError,
    TaskNotRetryableError,
)
from app.core.ownership import assert_owner
from app.core.pagination import PaginationParams
from app.core.task_events import publish_task_event
from app.core.time import now_utc_naive as _now_naive
from app.models import Report, Task, User
from app.repositories import rag_evaluation as rag_eval_repo
from app.repositories import task as task_repo
from app.schemas.base import Pagination

#: 重新入队的回调（由 API 层注入组合根实现，service 不依赖 Celery）
DispatchFn = Callable[[AsyncSession, Task], Awaitable[str]]

CANCELLABLE_STATUSES = {"pending", "running"}
ACTIVE_STATUSES = ("pending", "running")


async def ensure_no_running_task(
    session: AsyncSession,
    *,
    datasource_id: uuid.UUID,
    task_type: str,
) -> None:
    """同数据源同类任务在跑 → 409 TASK_ALREADY_RUNNING。"""
    running = await task_repo.count_active_by_type(
        session,
        datasource_id=datasource_id,
        task_type=task_type,
        active_statuses=ACTIVE_STATUSES,
    )
    if running:
        raise TaskAlreadyRunningError(
            details={"datasource_id": str(datasource_id), "task_type": task_type}
        )


async def create_task(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    datasource_id: uuid.UUID | None,
    task_type: str,
    task_name: str,
    params: dict | None = None,
    check_running: bool = False,
) -> Task:
    """统一的任务创建入口（可选同数据源同类并发护栏）。"""
    if check_running and datasource_id is not None:
        await ensure_no_running_task(session, datasource_id=datasource_id, task_type=task_type)
    task = Task(
        task_type=task_type,
        task_name=task_name[:255],
        datasource_id=datasource_id,
        user_id=user_id,
        params=params or {},
        status="pending",
        progress=0,
    )
    session.add(task)
    await session.flush()
    await session.refresh(task)
    return task


async def _get_or_404(session: AsyncSession, task_id: uuid.UUID, user: User) -> Task:
    task = await task_repo.get_by_id(session, task_id)
    if task is None:
        raise TaskNotFoundError(details={"task_id": str(task_id)})
    assert_owner(task.user_id, user)
    return task


async def get_by_ids(session: AsyncSession, task_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, Task]:
    """按 ID 批量查任务（用于 RAG 评测等聚合视图补充任务状态）。"""
    return await task_repo.get_by_ids(session, task_ids)


async def list_recent_for_stream(
    session: AsyncSession, *, user: User, limit: int = 50
) -> list[Task]:
    """SSE 进度流查询最近任务快照。"""
    return await task_repo.list_recent_for_stream(session, user=user, limit=limit)


async def list_tasks(
    session: AsyncSession,
    *,
    user: User,
    params: PaginationParams,
    datasource_id: uuid.UUID | None = None,
    task_type: str | None = None,
    status: str | None = None,
) -> tuple[list[Task], Pagination]:
    return await task_repo.list_tasks(
        session,
        user=user,
        params=params,
        datasource_id=datasource_id,
        task_type=task_type,
        status=status,
    )


async def get(session: AsyncSession, *, user: User, task_id: uuid.UUID) -> Task:
    return await _get_or_404(session, task_id, user)


def _revoke(celery_task_id: str) -> None:
    """撤销排队中的 Celery 任务（不 terminate，避免中断正在写库的事务）。"""
    try:
        from app.core.celery import celery_app

        celery_app.control.revoke(celery_task_id, terminate=False)
    except Exception as exc:  # noqa: BLE001 - broker 不可用不应阻塞取消
        logger.warning("celery revoke failed task_id={} error={}", celery_task_id, exc)


async def _dispatch_retry(session: AsyncSession, task: Task, dispatch: DispatchFn) -> str:
    """按 task_type 重新入队，返回新的 celery task id。

    执行器注册表集中在 ``composition/executors``，这里不再反向 import 各业务服务。
    """
    return await dispatch(session, task)


async def cancel(session: AsyncSession, *, user: User, task_id: uuid.UUID) -> Task:
    task = await _get_or_404(session, task_id, user)
    if task.status not in CANCELLABLE_STATUSES:
        raise TaskNotCancellableError(details={"status": task.status})

    now = _now_naive()
    task.mark_cancelled(completed_at=now)

    # 报告任务：同步把报告置为失败，避免前端一直显示 generating
    if task.task_type == "report":
        report_id = (task.params or {}).get("report_id")
        if report_id:
            report = await session.get(Report, uuid.UUID(str(report_id)))
            if report is not None and report.status == "generating":
                report.mark_failed("cancelled by user", completed_at=now)
    elif task.task_type == "rag_eval":
        run = await rag_eval_repo.get_run_by_task_id(session, task.id)
        if run is not None and run.status in CANCELLABLE_STATUSES:
            run.mark_cancelled(completed_at=now)

    if task.celery_task_id:
        _revoke(task.celery_task_id)

    from app.services import audit_service

    await audit_service.record_low_risk(
        session,
        action="task.cancel",
        resource_type="task",
        user_id=user.id,
        resource_id=task.id,
        details={"task_type": task.task_type},
    )
    await session.flush()
    await session.refresh(task)
    await publish_task_event(str(task.id))
    return task


async def retry(
    session: AsyncSession, *, user: User, task_id: uuid.UUID, dispatch: DispatchFn
) -> Task:
    task = await _get_or_404(session, task_id, user)
    if task.status != "failed":
        raise TaskNotRetryableError(details={"status": task.status})

    # 清理上一次的残留状态，避免前端看到旧进度/旧结果
    task.status = "pending"
    task.progress = 0
    task.current_step = None
    task.result = None
    task.error_message = None
    task.started_at = None
    task.completed_at = None
    task.retry_count = (task.retry_count or 0) + 1

    from app.services import audit_service

    await audit_service.record_low_risk(
        session,
        action="task.retry",
        resource_type="task",
        user_id=user.id,
        resource_id=task.id,
        details={"task_type": task.task_type, "retry_count": task.retry_count},
    )
    # P0-4：先提交重试状态，避免 Worker 抢跑读到旧的 failed 状态；入队失败回写 failed
    await session.commit()
    try:
        task.celery_task_id = await _dispatch_retry(session, task, dispatch)
    except Exception as exc:  # noqa: BLE001
        task.status = "failed"
        task.error_message = f"enqueue_failed: {type(exc).__name__}: {exc}"[:1000]
        await session.commit()
        raise
    await session.commit()
    await session.refresh(task)
    await publish_task_event(str(task.id))
    return task


__all__ = [
    "ACTIVE_STATUSES",
    "CANCELLABLE_STATUSES",
    "cancel",
    "create_task",
    "ensure_no_running_task",
    "get",
    "get_by_ids",
    "list_recent_for_stream",
    "list_tasks",
    "retry",
]
