"""LLM 成本与 Token 用量 API（P2-4）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.database import get_db
from app.models import User
from app.schemas.cost import LlmCostSummary
from app.services import cost_service

router = APIRouter()

READ_ROLES = ("platform_admin", "tenant_admin", "user", "viewer")


@router.get(
    "/summary",
    response_model=LlmCostSummary,
    response_model_by_alias=False,
    summary="LLM 成本与 Token 用量汇总（按日/按模型/按来源）",
)
async def get_cost_summary(
    days: int = Query(default=7, ge=1, le=90),
    user: User = Depends(require_roles(*READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> LlmCostSummary:
    return await cost_service.get_llm_cost_summary(session, user=user, days=days)


__all__ = ["router"]
