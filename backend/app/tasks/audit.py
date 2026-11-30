"""审计 Outbox 投递与清理 Celery 任务（M4-A PR-4b）。

- ``tasks.dispatch_audit_outbox``：每 5 秒批量读取 ``audit_outbox(status='pending')``，
  按 ``event_id`` 幂等投递至 ``audit_logs``；
- ``tasks.purge_audit_outbox``：每日凌晨清理超过 30 天的 ``delivered`` 记录（绝不删 ``pending``）。
"""
from __future__ import annotations

from datetime import datetime

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.async_task import run_task
from app.core.celery import celery_app
from app.services import audit_service


async def run_dispatch_audit_outbox(
    session: AsyncSession | None = None,
    *,
    limit: int = audit_service.DEFAULT_OUTBOX_BATCH_SIZE,
    now: datetime | None = None,
) -> dict[str, int]:
    """执行一次 outbox 批次投递（可注入 session 便于测试）。"""
    if session is not None:
        return await audit_service.dispatch_outbox_batch(session, limit=limit, now=now)

    from app.core.database import SessionLocal

    async with SessionLocal() as db:
        result = await audit_service.dispatch_outbox_batch(db, limit=limit, now=now)
        await db.commit()
    if result["fetched"] > 0:
        logger.info(
            "audit outbox dispatched scope=platform fetched={} delivered={} failed={}",
            result["fetched"],
            result["delivered"],
            result["failed"],
        )
    return result


async def run_purge_audit_outbox(
    session: AsyncSession | None = None,
    *,
    retention_days: int = audit_service.DEFAULT_OUTBOX_RETENTION_DAYS,
    now: datetime | None = None,
) -> dict[str, int]:
    """执行一次已投递 outbox 清理（可注入 session 便于测试）。"""
    if session is not None:
        return await audit_service.purge_delivered_outbox(
            session, retention_days=retention_days, now=now
        )

    from app.core.database import SessionLocal

    async with SessionLocal() as db:
        result = await audit_service.purge_delivered_outbox(
            db, retention_days=retention_days, now=now
        )
        await db.commit()
    logger.info(
        "audit outbox purged scope=platform purged={} retention_days={}",
        result["purged"],
        result["retention_days"],
    )
    return result


@celery_app.task(name="tasks.dispatch_audit_outbox")
def dispatch_audit_outbox_task() -> dict[str, int]:
    return run_task(run_dispatch_audit_outbox())


@celery_app.task(name="tasks.purge_audit_outbox")
def purge_audit_outbox_task() -> dict[str, int]:
    return run_task(run_purge_audit_outbox())


__all__: list[str] = [
    "dispatch_audit_outbox_task",
    "purge_audit_outbox_task",
    "run_dispatch_audit_outbox",
    "run_purge_audit_outbox",
]
