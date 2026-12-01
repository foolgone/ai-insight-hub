"""审计写入与 Outbox 投递服务（M4-A PR-4b）。

分层策略：
- 高风险事件（``record_high_risk`` / ``record_high_risk_isolated``）：
  写入 ``audit_outbox``（与业务同事务，或只读高风险场景使用独立短事务）；
  写入失败绝不吞掉，确保业务回滚或拒绝执行。
- 低风险事件（``record_low_risk``）：
  在 ``SAVEPOINT``（``session.begin_nested()``）内直接写 ``audit_logs``；
  失败仅回滚该 savepoint 并记 ``audit_write_failed`` 告警，不阻塞主事务。
- 后台投递（``dispatch_outbox_batch``）：
  批量读取 ``pending`` 记录，按 ``event_id`` 幂等写入 ``audit_logs``；
  失败按 5s / 30s / 300s 退避重试。
- 后台清理（``purge_delivered_outbox``）：
  仅清理 30 天前的 ``delivered`` 记录，绝不清理 ``pending``。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SessionLocal
from app.core.pagination import PaginationParams
from app.core.tenancy import tenant_scope
from app.models import AuditLog, AuditOutbox, User
from app.repositories import audit_log as audit_log_repo
from app.schemas.base import Pagination

HIGH_RISK_ACTIONS: frozenset[str] = frozenset(
    {
        "tenant.cross_access",
        "credential.create",
        "credential.update",
        "credential.delete",
        "data.delete",
        "data.export",
        "tenant.status.change",
        "run.recovered_stale",
    }
)

OUTBOX_BACKOFF_SECONDS: tuple[int, ...] = (5, 30, 300)
DEFAULT_OUTBOX_BATCH_SIZE = 100
DEFAULT_OUTBOX_RETENTION_DAYS = 30


def compute_next_backoff_seconds(attempts: int) -> int:
    """根据已失败次数（1-based）返回退避秒数：5s -> 30s -> 300s。"""
    idx = min(max(attempts - 1, 0), len(OUTBOX_BACKOFF_SECONDS) - 1)
    return OUTBOX_BACKOFF_SECONDS[idx]


async def record_high_risk(
    session: AsyncSession,
    *,
    action: str,
    resource_type: str,
    event_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    resource_id: uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    details: dict[str, Any] | None = None,
    request_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AuditOutbox:
    """高风险写操作审计：与业务共用同一事务，失败直接抛出以回滚业务。"""
    return await audit_log_repo.enqueue_outbox(
        session,
        action=action,
        resource_type=resource_type,
        event_id=event_id,
        user_id=user_id,
        tenant_id=tenant_id,
        resource_id=resource_id,
        before=before,
        after=after,
        details=details,
        request_id=request_id,
        ip_address=ip_address,
        user_agent=user_agent,
    )


async def record_high_risk_isolated(
    *,
    action: str,
    resource_type: str,
    event_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    resource_id: uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    details: dict[str, Any] | None = None,
    request_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AuditOutbox:
    """高风险只读操作审计（如导出、跨租户拦截）：独立短事务落 outbox，失败则拒绝访问。"""
    async with SessionLocal() as isolated_session:
        row = await record_high_risk(
            isolated_session,
            action=action,
            resource_type=resource_type,
            event_id=event_id,
            user_id=user_id,
            tenant_id=tenant_id,
            resource_id=resource_id,
            before=before,
            after=after,
            details=details,
            request_id=request_id,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        await isolated_session.commit()
        return row


async def record_low_risk(
    session: AsyncSession,
    *,
    action: str,
    resource_type: str,
    event_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    resource_id: uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    details: dict[str, Any] | None = None,
    request_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AuditLog | None:
    """低风险事件审计：在 SAVEPOINT 内写 ``audit_logs``，失败仅回滚 savepoint 并告警。"""
    try:
        async with session.begin_nested():
            return await audit_log_repo.add_audit_log(
                session,
                action=action,
                resource_type=resource_type,
                event_id=event_id,
                user_id=user_id,
                tenant_id=tenant_id,
                resource_id=resource_id,
                before=before,
                after=after,
                details=details,
                request_id=request_id,
                ip_address=ip_address,
                user_agent=user_agent,
            )
    except Exception as exc:  # noqa: BLE001 - 低风险审计失败不得阻塞主事务
        logger.warning(
            "audit_write_failed action={} resource_type={} tenant_id={} err={}",
            action,
            resource_type,
            tenant_id,
            exc,
        )
        return None


async def dispatch_outbox_batch(
    session: AsyncSession,
    *,
    limit: int = DEFAULT_OUTBOX_BATCH_SIZE,
    now: datetime | None = None,
) -> dict[str, int]:
    """拉取一批 ``pending`` outbox 事件并幂等投递到 ``audit_logs``。"""
    ts = now or datetime.utcnow()
    rows = await audit_log_repo.fetch_pending_outbox(session, now=ts, limit=limit)
    delivered = 0
    failed = 0

    for row in rows:
        try:
            async with session.begin_nested():
                await audit_log_repo.insert_audit_idempotent(
                    session,
                    event_id=row.event_id,
                    user_id=row.user_id,
                    tenant_id=row.tenant_id,
                    action=row.action,
                    resource_type=row.resource_type,
                    resource_id=row.resource_id,
                    before=row.before,
                    after=row.after,
                    details=row.details,
                    request_id=row.request_id,
                    ip_address=row.ip_address,
                    user_agent=row.user_agent,
                )
                await audit_log_repo.mark_outbox_delivered(
                    session,
                    outbox_id=row.id,
                    delivered_at=ts,
                )
            delivered += 1
        except Exception as exc:  # noqa: BLE001 - 单条投递失败不影响同批其余事件
            failed += 1
            next_attempts = int(row.attempts or 0) + 1
            backoff_s = compute_next_backoff_seconds(next_attempts)
            next_at = ts + timedelta(seconds=backoff_s)
            await audit_log_repo.mark_outbox_retry(
                session,
                outbox_id=row.id,
                attempts=next_attempts,
                next_attempt_at=next_at,
            )
            logger.warning(
                "audit_outbox_dispatch_failed outbox_id={} event_id={} "
                "attempts={} next_backoff_s={} err={}",
                row.id,
                row.event_id,
                next_attempts,
                backoff_s,
                exc,
            )

    return {"fetched": len(rows), "delivered": delivered, "failed": failed}


async def purge_delivered_outbox(
    session: AsyncSession,
    *,
    retention_days: int = DEFAULT_OUTBOX_RETENTION_DAYS,
    now: datetime | None = None,
) -> dict[str, int]:
    """清理超过 ``retention_days`` 天的已投递 outbox 记录（绝不删除 pending）。"""
    ts = now or datetime.utcnow()
    cutoff = ts - timedelta(days=retention_days)
    purged = await audit_log_repo.purge_delivered_outbox(session, cutoff=cutoff)
    if purged > 0:
        await record_low_risk(
            session,
            action="audit.cleanup",
            resource_type="audit_outbox",
            details={
                "purged": purged,
                "retention_days": retention_days,
                "cutoff": cutoff.isoformat(),
            },
        )
    return {"purged": purged, "retention_days": retention_days}


async def list_audit_logs(
    session: AsyncSession,
    *,
    user: User,
    action: str | None = None,
    resource_type: str | None = None,
    user_id: uuid.UUID | None = None,
    params: PaginationParams,
) -> tuple[list[AuditLog], Pagination]:
    """按当前租户作用域分页查询审计日志（只读）。"""
    return await audit_log_repo.list_audit_logs(
        session,
        tenant_id=tenant_scope(user),
        action=action,
        resource_type=resource_type,
        user_id=user_id,
        params=params,
    )


__all__ = [
    "DEFAULT_OUTBOX_BATCH_SIZE",
    "DEFAULT_OUTBOX_RETENTION_DAYS",
    "HIGH_RISK_ACTIONS",
    "OUTBOX_BACKOFF_SECONDS",
    "compute_next_backoff_seconds",
    "dispatch_outbox_batch",
    "list_audit_logs",
    "purge_delivered_outbox",
    "record_high_risk",
    "record_high_risk_isolated",
    "record_low_risk",
]
