"""audit_logs 与 audit_outbox 仓储（M4-A PR-2 / PR-4b）。

职责：
- 敏感字段脱敏（``sanitize_audit_payload``）；
- 写入 ``audit_logs``（含按 ``event_id`` 幂等的 ``ON CONFLICT DO NOTHING``）；
- 高风险事件写入 ``audit_outbox``（与业务同事务）；
- 后台 dispatcher 读取 ``pending`` 批次、标记 ``delivered`` 或重试退避、清理 30 天前 ``delivered`` 记录。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PaginationParams
from app.models import AuditLog, AuditOutbox
from app.repositories.pagination import paginate
from app.schemas.base import Pagination

# 禁止落盘明文的敏感键名片段（大小写不敏感）
_SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "credential",
    "private_key",
    "access_key",
    "refresh_key",
)

_REDACTED = "[REDACTED]"


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(tok in lowered for tok in _SENSITIVE_KEY_TOKENS)


def _sanitize_value(value: Any, *, _depth: int = 0) -> Any:
    if _depth > 8:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                sanitized[key_str] = _REDACTED
            else:
                sanitized[key_str] = _sanitize_value(v, _depth=_depth + 1)
        return sanitized
    if isinstance(value, list):
        return [_sanitize_value(item, _depth=_depth + 1) for item in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def sanitize_audit_payload(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    """递归脱敏审计载荷中的敏感键（``api_key`` / ``password`` / ``token`` 等）。"""
    if payload is None:
        return None
    result = _sanitize_value(payload, _depth=0)
    return result if isinstance(result, dict) else {"value": result}


async def add_cross_tenant_access(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    target_tenant_id: uuid.UUID,
    actor_tenant_id: uuid.UUID,
    method: str,
    path: str,
    ip_address: str | None,
    user_agent: str | None,
) -> AuditLog:
    row = AuditLog(
        event_id=uuid.uuid4(),
        user_id=user_id,
        tenant_id=target_tenant_id,
        action="tenant.cross_access",
        resource_type="tenant",
        resource_id=target_tenant_id,
        details=sanitize_audit_payload(
            {
                "actor_tenant_id": str(actor_tenant_id),
                "target_tenant_id": str(target_tenant_id),
                "method": method,
                "path": path,
            }
        ),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    session.add(row)
    await session.flush()
    return row


async def add_audit_log(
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
) -> AuditLog:
    """直接写入一条 ``audit_logs``（低风险事件在 SAVEPOINT 内调用）。"""
    row = AuditLog(
        event_id=event_id or uuid.uuid4(),
        user_id=user_id,
        tenant_id=tenant_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        before=sanitize_audit_payload(before),
        after=sanitize_audit_payload(after),
        details=sanitize_audit_payload(details) or {},
        request_id=request_id,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    session.add(row)
    await session.flush()
    return row


async def insert_audit_idempotent(
    session: AsyncSession,
    *,
    event_id: uuid.UUID,
    action: str,
    resource_type: str,
    user_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    resource_id: uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    details: dict[str, Any] | None = None,
    request_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> bool:
    """按 ``event_id`` 幂等写入 ``audit_logs``（``ON CONFLICT (event_id) DO NOTHING``）。

    返回 ``True`` 表示新写入，``False`` 表示该 ``event_id`` 已存在（幂等忽略）。
    """
    stmt = (
        pg_insert(AuditLog)
        .values(
            event_id=event_id,
            user_id=user_id,
            tenant_id=tenant_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            before=sanitize_audit_payload(before),
            after=sanitize_audit_payload(after),
            details=sanitize_audit_payload(details) or {},
            request_id=request_id,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        .on_conflict_do_nothing(index_elements=["event_id"])
    )
    result = await session.execute(stmt)
    return bool(getattr(result, "rowcount", 0))


async def enqueue_outbox(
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
    now: datetime | None = None,
) -> AuditOutbox:
    """高风险事件写入 ``audit_outbox``（与业务同事务；失败则业务事务一起回滚）。"""
    ts = now or datetime.utcnow()
    row = AuditOutbox(
        event_id=event_id or uuid.uuid4(),
        user_id=user_id,
        tenant_id=tenant_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        before=sanitize_audit_payload(before),
        after=sanitize_audit_payload(after),
        details=sanitize_audit_payload(details) or {},
        request_id=request_id,
        ip_address=ip_address,
        user_agent=user_agent,
        status="pending",
        attempts=0,
        next_attempt_at=ts,
        created_at=ts,
    )
    session.add(row)
    await session.flush()
    return row


async def fetch_pending_outbox(
    session: AsyncSession,
    *,
    now: datetime,
    limit: int = 100,
) -> list[AuditOutbox]:
    """按 ``next_attempt_at <= now`` 拉取待投递的高风险审计事件。"""
    stmt = (
        select(AuditOutbox)
        .where(AuditOutbox.status == "pending", AuditOutbox.next_attempt_at <= now)
        .order_by(AuditOutbox.id.asc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def mark_outbox_delivered(
    session: AsyncSession,
    *,
    outbox_id: int,
    delivered_at: datetime,
) -> None:
    await session.execute(
        update(AuditOutbox)
        .where(AuditOutbox.id == outbox_id)
        .values(status="delivered", delivered_at=delivered_at)
    )


async def mark_outbox_retry(
    session: AsyncSession,
    *,
    outbox_id: int,
    attempts: int,
    next_attempt_at: datetime,
) -> None:
    await session.execute(
        update(AuditOutbox)
        .where(AuditOutbox.id == outbox_id)
        .values(attempts=attempts, next_attempt_at=next_attempt_at)
    )


async def purge_delivered_outbox(
    session: AsyncSession,
    *,
    cutoff: datetime,
) -> int:
    """清理早于 ``cutoff`` 的已投递（``delivered``）记录；绝不删除 ``pending`` 记录。"""
    stmt = delete(AuditOutbox).where(
        AuditOutbox.status == "delivered",
        AuditOutbox.delivered_at.is_not(None),
        AuditOutbox.delivered_at < cutoff,
    )
    result = await session.execute(stmt)
    return int(getattr(result, "rowcount", 0) or 0)


async def list_audit_logs(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID | None = None,
    action: str | None = None,
    resource_type: str | None = None,
    user_id: uuid.UUID | None = None,
    params: PaginationParams,
) -> tuple[list[AuditLog], Pagination]:
    """按租户与可选筛选条件分页查询 ``audit_logs``（按时间倒序）。"""
    stmt = select(AuditLog)
    if tenant_id is not None:
        stmt = stmt.where(AuditLog.tenant_id == tenant_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if resource_type:
        stmt = stmt.where(AuditLog.resource_type == resource_type)
    if user_id is not None:
        stmt = stmt.where(AuditLog.user_id == user_id)
    stmt = stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
    return await paginate(session, stmt, params)


__all__: list[str] = [
    "add_audit_log",
    "add_cross_tenant_access",
    "enqueue_outbox",
    "fetch_pending_outbox",
    "insert_audit_idempotent",
    "list_audit_logs",
    "mark_outbox_delivered",
    "mark_outbox_retry",
    "purge_delivered_outbox",
    "sanitize_audit_payload",
]
