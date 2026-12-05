"""租户仓储（``tenants`` 表的数据访问，只负责 SQL）。"""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant


async def get_by_id(session: AsyncSession, tenant_id: uuid.UUID) -> Tenant | None:
    return await session.get(Tenant, tenant_id)


async def list_active_by_kind(session: AsyncSession, *, kind: str) -> list[Tenant]:
    rows = await session.scalars(
        select(Tenant)
        .where(Tenant.kind == kind, Tenant.status == "active")
        .order_by(Tenant.created_at.asc())
    )
    return list(rows.all())


__all__ = ["get_by_id", "list_active_by_kind"]
