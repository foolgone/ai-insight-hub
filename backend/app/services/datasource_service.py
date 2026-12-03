"""数据源服务（API 设计 §5；删除语义按计划 D-06）。

- 创建：按 ``users.quota.max_datasources`` 校验配额（默认 10）；
- 列表/详情：admin 全量，其余仅本人；
- 删除：默认软删（``deleted_at``），``force=true`` 物理删除并统计级联记录数。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    DataSourceNotFoundError,
    DataSourceQuotaExceededError,
)
from app.core.ownership import assert_owner
from app.core.pagination import PaginationParams
from app.core.tenancy import require_tenant, tenant_id_for_write
from app.models import DataSource, User
from app.repositories import datasource as datasource_repo
from app.schemas.base import Pagination
from app.schemas.datasource import DataSourceCreate, DataSourceUpdate
from app.services import datasource_type_service

DEFAULT_MAX_DATASOURCES = 10


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _quota_limit(user: User) -> int:
    quota = user.quota or {}
    try:
        return int(quota.get("max_datasources", DEFAULT_MAX_DATASOURCES))
    except (TypeError, ValueError):
        return DEFAULT_MAX_DATASOURCES


async def _get_or_404(session: AsyncSession, datasource_id: uuid.UUID, user: User) -> DataSource:
    datasource = await datasource_repo.get_by_id(session, datasource_id)
    if datasource is None or datasource.deleted_at is not None:
        raise DataSourceNotFoundError(details={"datasource_id": str(datasource_id)})
    require_tenant(datasource, user, DataSourceNotFoundError)
    assert_owner(datasource.user_id, user)
    return datasource


async def create(session: AsyncSession, *, user: User, data: DataSourceCreate) -> DataSource:
    # 类型必须是该用户字典表中存在且启用的 code（迁移 015 起按用户隔离）
    await datasource_type_service.ensure_usable(session, user.id, data.type)

    used = await datasource_repo.count_active_by_user(session, user.id)
    limit = _quota_limit(user)
    if used >= limit:
        raise DataSourceQuotaExceededError(details={"max_datasources": limit, "current": used})

    datasource = await datasource_repo.add(
        session,
        DataSource(
            tenant_id=tenant_id_for_write(user),
            name=data.name,
            description=data.description,
            type=data.type,
            user_id=user.id,
            config=data.config.model_dump(mode="json"),
        ),
    )

    if data.init_seed_knowledge:
        from app.data.seed_knowledge import seed_knowledge

        seeded = await seed_knowledge(session, datasource.id, tenant_id=datasource.tenant_id)
        if seeded:
            await session.refresh(datasource)

    return datasource


async def list_datasources(
    session: AsyncSession,
    *,
    user: User,
    params: PaginationParams,
    status: str | None = None,
    data_source_type: str | None = None,
    search: str | None = None,
) -> tuple[list[DataSource], Pagination]:
    return await datasource_repo.list_datasources(
        session,
        user=user,
        params=params,
        status=status,
        data_source_type=data_source_type,
        search=search,
    )


async def get(session: AsyncSession, *, user: User, datasource_id: uuid.UUID) -> DataSource:
    return await _get_or_404(session, datasource_id, user)


async def update(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID,
    data: DataSourceUpdate,
) -> DataSource:
    datasource = await _get_or_404(session, datasource_id, user)
    payload = data.model_dump(exclude_unset=True)

    if payload.get("name") is not None:
        datasource.name = payload["name"]
    if "description" in payload:
        datasource.description = payload["description"]
    if payload.get("type") is not None:
        await datasource_type_service.ensure_usable(session, user.id, payload["type"])
        datasource.type = payload["type"]
    if data.config is not None:
        merged = dict(datasource.config or {})
        merged.update(data.config.model_dump(exclude_unset=True, mode="json"))
        datasource.config = merged

    datasource.updated_at = _now_naive()
    await session.flush()
    await session.refresh(datasource)
    return datasource


async def delete(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID,
    force: bool = False,
) -> tuple[str, int]:
    datasource = await _get_or_404(session, datasource_id, user)

    if not force:
        datasource.deleted_at = _now_naive()
        from app.services import audit_service

        await audit_service.record_high_risk(
            session,
            action="data.delete",
            resource_type="datasource",
            user_id=user.id,
            tenant_id=datasource.tenant_id,
            resource_id=datasource.id,
            before={"name": datasource.name, "status": datasource.status},
            details={"force": False},
        )
        await session.flush()
        return "Data source deleted successfully", 0

    deleted_records = await datasource_repo.count_related_records(session, datasource.id)
    before_snapshot = {"name": datasource.name, "status": datasource.status}
    ds_id = datasource.id
    ds_tenant_id = datasource.tenant_id
    await datasource_repo.delete(session, datasource)
    from app.services import audit_service

    await audit_service.record_high_risk(
        session,
        action="data.delete",
        resource_type="datasource",
        user_id=user.id,
        tenant_id=ds_tenant_id,
        resource_id=ds_id,
        before=before_snapshot,
        details={"force": True, "deleted_records": deleted_records},
    )
    await session.flush()
    return "Data source deleted successfully", deleted_records


__all__ = [
    "DEFAULT_MAX_DATASOURCES",
    "create",
    "delete",
    "get",
    "list_datasources",
    "update",
]
