"""租户只读查询（M4-A PR-2）。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant, User
from app.repositories import tenant as tenant_repo

CUSTOMER_KIND = "customer"


async def list_visible_tenants(session: AsyncSession, *, user: User) -> list[Tenant]:
    """普通用户只看自己租户；platform_admin 看 customer 租户；sentinel 永不返回。"""
    if user.role == "platform_admin":
        return await tenant_repo.list_active_by_kind(session, kind=CUSTOMER_KIND)

    tenant = await tenant_repo.get_by_id(session, user.tenant_id)
    if tenant is None or tenant.kind != CUSTOMER_KIND:
        return []
    return [tenant]


__all__ = ["list_visible_tenants"]
