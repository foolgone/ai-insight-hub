"""LLM 成本与 Token 用量统计服务（P2-4）。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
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


async def get_llm_cost_summary(
    session: AsyncSession,
    *,
    user: User,
    days: int = 7,
    now: datetime | None = None,
) -> LlmCostSummary:
    """按租户/角色聚合近 N 天 LLM 成本与 Token 用量。

    - ``platform_admin`` / ``tenant_admin``：查看当前租户全量统计；
    - ``user`` / ``viewer``：仅查看本人在当前租户下的调用统计。
    """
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


__all__ = ["get_llm_cost_summary"]
