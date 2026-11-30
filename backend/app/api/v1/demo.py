"""管理员一键演示数据初始化与重置路由（P1）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.database import get_db
from app.models.user import User
from app.schemas.demo_seed import DemoResetResponse, DemoSeedRequest, DemoSeedResponse
from app.services import demo_seed_service

router = APIRouter()
ADMIN_ROLES = ("platform_admin", "tenant_admin")


@router.post(
    "/seed",
    response_model=DemoSeedResponse,
    response_model_by_alias=False,
    summary="管理员一键初始化或重置演示数据",
)
async def seed_demo(
    payload: DemoSeedRequest | None = None,
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DemoSeedResponse:
    body = payload or DemoSeedRequest()
    result = await demo_seed_service.seed_demo_data(session, user=user, reset=body.reset)
    await session.commit()
    return result


@router.post(
    "/reset",
    response_model=DemoResetResponse,
    response_model_by_alias=False,
    summary="管理员清空当前租户演示数据",
)
async def reset_demo(
    user: User = Depends(require_roles(*ADMIN_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DemoResetResponse:
    result = await demo_seed_service.reset_demo_data(session, user=user)
    await session.commit()
    return result
