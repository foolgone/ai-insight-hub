"""审计日志只读查询 API（M4-A PR-4b）。

仅允许 ``platform_admin`` 与 ``tenant_admin`` 查询当前租户下的审计记录。
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import pagination_params, require_roles
from app.core.database import get_db
from app.core.pagination import PaginationParams
from app.models import User
from app.schemas.audit import AuditLogRead
from app.schemas.base import Page
from app.services import audit_service

router = APIRouter()

ADMIN_ROLES = ("platform_admin", "tenant_admin")


@router.get(
    "",
    response_model=Page[AuditLogRead],
    response_model_by_alias=False,
    summary="审计日志分页查询（仅租户/平台管理员）",
)
async def list_audit_logs(
    action: str | None = Query(default=None, max_length=100),
    resource_type: str | None = Query(default=None, max_length=100),
    user_id: uuid.UUID | None = Query(default=None),
    params: PaginationParams = Depends(pagination_params),
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> Page[AuditLogRead]:
    rows, pagination = await audit_service.list_audit_logs(
        session,
        user=user,
        action=action,
        resource_type=resource_type,
        user_id=user_id,
        params=params,
    )
    items = [
        AuditLogRead(
            id=row.id,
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
            ip_address=str(row.ip_address) if row.ip_address is not None else None,
            user_agent=row.user_agent,
            created_at=row.created_at,
        )
        for row in rows
    ]
    return Page[AuditLogRead](items=items, pagination=pagination)


__all__ = ["router"]
