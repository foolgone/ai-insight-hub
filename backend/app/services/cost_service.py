"""LLM 成本与 Token 用量统计及预算治理服务（P2-4 / M4-A）。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import InsufficientCreditsError
from app.core.tenancy import tenant_scope
from app.models import User
from app.repositories import llm_calls as llm_calls_repo
from app.schemas.cost import (
    LlmCostSummary,
    LlmDailyUsage,
    LlmKeySourceBreakdown,
    LlmModelUsage,
)

ADMIN_ROLES = frozenset({"platform_admin", "tenant_admin", "admin"})


def validate_pricing_config() -> dict[str, Any]:
    """校验模型价格表是否已配置非 0 单价，返回版本与状态。"""
    p_in = float(settings.LLM_PRICE_INPUT_PER_MTOK)
    p_out = float(settings.LLM_PRICE_OUTPUT_PER_MTOK)
    configured = p_in > 0 and p_out > 0
    if not configured:
        logger.warning(
            "pricing_config_missing version={} input_price={} output_price={}",
            settings.LLM_PRICING_VERSION,
            p_in,
            p_out,
        )
    return {
        "pricing_version": settings.LLM_PRICING_VERSION,
        "pricing_configured": configured,
        "input_price": p_in,
        "output_price": p_out,
    }


def _month_start(current: datetime) -> datetime:
    return current.replace(day=1, hour=0, minute=0, second=0, microsecond=0, tzinfo=None)


def _budget_status(ratio: float) -> str:
    if ratio >= 1.0:
        return "exceeded"
    if ratio >= float(settings.COST_ALERT_THRESHOLD):
        return "warning"
    return "ok"


async def assert_budget_available(
    session: AsyncSession,
    *,
    user: User,
    now: datetime | None = None,
) -> None:
    """优雅停机守卫（graceful stop）：预算达 100% 时拒绝新任务入队，不硬杀运行中任务。"""
    current = now or datetime.now(timezone.utc)
    today_start = current.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    month_start = _month_start(current)
    scoped_tenant = tenant_scope(user)

    monthly_limit = float(settings.MONTHLY_COST_LIMIT)
    if monthly_limit > 0:
        month_cost = await llm_calls_repo.sum_server_cost_since(
            session, since=month_start, tenant_id=scoped_tenant
        )
        if month_cost >= monthly_limit:
            raise InsufficientCreditsError(
                "Monthly cost budget exhausted",
                details={
                    "scope": "monthly",
                    "month_cost": round(month_cost, 6),
                    "monthly_limit": monthly_limit,
                },
            )

    daily_limit = float(settings.DAILY_COST_LIMIT)
    if daily_limit > 0:
        day_cost = await llm_calls_repo.sum_server_cost_since(
            session, since=today_start, tenant_id=scoped_tenant
        )
        if day_cost >= daily_limit:
            raise InsufficientCreditsError(
                "Daily cost budget exhausted",
                details={
                    "scope": "daily",
                    "today_cost": round(day_cost, 6),
                    "daily_limit": daily_limit,
                },
            )


async def get_llm_cost_summary(
    session: AsyncSession,
    *,
    user: User,
    days: int = 7,
    now: datetime | None = None,
) -> LlmCostSummary:
    """按租户/角色聚合近 N 天 LLM 成本、Token 用量与当月预算状态。"""
    clamped_days = max(1, min(int(days), 90))
    current = now or datetime.now(timezone.utc)
    today_start = current.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    since = today_start - timedelta(days=clamped_days - 1)

    scoped_tenant = tenant_scope(user)
    scoped_user = None if user.role in ADMIN_ROLES else user.id

    totals = await llm_calls_repo.aggregate_totals(
        session,
        since=since,
        tenant_id=scoped_tenant,
        user_id=scoped_user,
    )
    daily_rows = await llm_calls_repo.aggregate_daily(
        session,
        since=since,
        tenant_id=scoped_tenant,
        user_id=scoped_user,
    )
    model_rows = await llm_calls_repo.aggregate_by_model(
        session,
        since=since,
        tenant_id=scoped_tenant,
        user_id=scoped_user,
    )
    month_cost = await llm_calls_repo.sum_server_cost_since(
        session,
        since=_month_start(current),
        tenant_id=scoped_tenant,
    )

    daily_by_date = {item["date"]: item for item in daily_rows}
    filled_daily: list[LlmDailyUsage] = []
    for offset in range(clamped_days):
        day_str = (since + timedelta(days=offset)).date().isoformat()
        row = daily_by_date.get(day_str)
        if row:
            filled_daily.append(
                LlmDailyUsage(
                    date=day_str,
                    calls=row["calls"],
                    input_tokens=row["input_tokens"],
                    output_tokens=row["output_tokens"],
                    total_tokens=row["total_tokens"],
                    total_cost=round(row["total_cost"], 6),
                )
            )
        else:
            filled_daily.append(LlmDailyUsage(date=day_str))

    today_str = today_start.date().isoformat()
    today_cost = round(float(daily_by_date.get(today_str, {}).get("total_cost", 0.0)), 6)
    monthly_limit = float(settings.MONTHLY_COST_LIMIT)
    monthly_ratio = round(month_cost / monthly_limit, 4) if monthly_limit > 0 else 0.0
    pricing = validate_pricing_config()

    return LlmCostSummary(
        days=clamped_days,
        total_calls=totals["total_calls"],
        success_calls=totals["success_calls"],
        failed_calls=totals["failed_calls"],
        input_tokens=totals["input_tokens"],
        output_tokens=totals["output_tokens"],
        total_tokens=totals["total_tokens"],
        total_cost=round(totals["total_cost"], 6),
        daily_limit=float(settings.DAILY_COST_LIMIT),
        today_cost=today_cost,
        monthly_limit=monthly_limit,
        month_cost=round(month_cost, 6),
        monthly_ratio=monthly_ratio,
        budget_status=_budget_status(monthly_ratio),
        pricing_version=pricing["pricing_version"],
        pricing_configured=pricing["pricing_configured"],
        key_source=LlmKeySourceBreakdown(
            server_calls=totals["server_calls"],
            server_cost=round(totals["server_cost"], 6),
            user_calls=totals["user_calls"],
            user_cost=round(totals["user_cost"], 6),
        ),
        daily=filled_daily,
        by_model=[
            LlmModelUsage(
                service=item["service"],
                model=item["model"],
                calls=item["calls"],
                total_tokens=item["total_tokens"],
                total_cost=round(item["total_cost"], 6),
            )
            for item in model_rows
        ],
    )


__all__ = [
    "assert_budget_available",
    "get_llm_cost_summary",
    "validate_pricing_config",
]
