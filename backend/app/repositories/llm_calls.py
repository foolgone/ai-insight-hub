"""llm_calls 聚合查询仓储（P2-4）。

所有成本/Token 统计均以 ``llm_calls`` 表为唯一事实源。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import case, cast, Date, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LlmCall


def _scope_filters(
    *,
    since: datetime,
    tenant_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
) -> list[Any]:
    conds: list[Any] = [LlmCall.created_at >= since]
    if tenant_id is not None:
        conds.append(LlmCall.tenant_id == tenant_id)
    if user_id is not None:
        conds.append(LlmCall.user_id == user_id)
    return conds


async def aggregate_totals(
    session: AsyncSession,
    *,
    since: datetime,
    tenant_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    conds = _scope_filters(since=since, tenant_id=tenant_id, user_id=user_id)
    stmt = select(
        func.count(LlmCall.id).label("total_calls"),
        func.coalesce(
            func.sum(case((LlmCall.status == "success", 1), else_=0)),
            0,
        ).label("success_calls"),
        func.coalesce(
            func.sum(case((LlmCall.status == "failed", 1), else_=0)),
            0,
        ).label("failed_calls"),
        func.coalesce(func.sum(LlmCall.input_tokens), 0).label("input_tokens"),
        func.coalesce(func.sum(LlmCall.output_tokens), 0).label("output_tokens"),
        func.coalesce(func.sum(LlmCall.total_tokens), 0).label("total_tokens"),
        func.coalesce(func.sum(LlmCall.total_cost), 0).label("total_cost"),
        func.coalesce(
            func.sum(case((LlmCall.key_source == "server", 1), else_=0)),
            0,
        ).label("server_calls"),
        func.coalesce(
            func.sum(case((LlmCall.key_source == "server", LlmCall.total_cost), else_=0)),
            0,
        ).label("server_cost"),
        func.coalesce(
            func.sum(case((LlmCall.key_source == "user", 1), else_=0)),
            0,
        ).label("user_calls"),
        func.coalesce(
            func.sum(case((LlmCall.key_source == "user", LlmCall.total_cost), else_=0)),
            0,
        ).label("user_cost"),
    ).where(*conds)
    row = (await session.execute(stmt)).one()
    return {
        "total_calls": int(row.total_calls or 0),
        "success_calls": int(row.success_calls or 0),
        "failed_calls": int(row.failed_calls or 0),
        "input_tokens": int(row.input_tokens or 0),
        "output_tokens": int(row.output_tokens or 0),
        "total_tokens": int(row.total_tokens or 0),
        "total_cost": float(row.total_cost or 0),
        "server_calls": int(row.server_calls or 0),
        "server_cost": float(row.server_cost or 0),
        "user_calls": int(row.user_calls or 0),
        "user_cost": float(row.user_cost or 0),
    }


async def aggregate_daily(
    session: AsyncSession,
    *,
    since: datetime,
    tenant_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    conds = _scope_filters(since=since, tenant_id=tenant_id, user_id=user_id)
    day_col = cast(LlmCall.created_at, Date)
    stmt = (
        select(
            day_col.label("day"),
            func.count(LlmCall.id).label("calls"),
            func.coalesce(func.sum(LlmCall.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(LlmCall.output_tokens), 0).label("output_tokens"),
            func.coalesce(func.sum(LlmCall.total_tokens), 0).label("total_tokens"),
            func.coalesce(func.sum(LlmCall.total_cost), 0).label("total_cost"),
        )
        .where(*conds)
        .group_by(day_col)
        .order_by(day_col.asc())
    )
    rows = (await session.execute(stmt)).all()
    return [
        {
            "date": row.day.isoformat() if hasattr(row.day, "isoformat") else str(row.day),
            "calls": int(row.calls or 0),
            "input_tokens": int(row.input_tokens or 0),
            "output_tokens": int(row.output_tokens or 0),
            "total_tokens": int(row.total_tokens or 0),
            "total_cost": float(row.total_cost or 0),
        }
        for row in rows
    ]


async def aggregate_by_model(
    session: AsyncSession,
    *,
    since: datetime,
    tenant_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    conds = _scope_filters(since=since, tenant_id=tenant_id, user_id=user_id)
    stmt = (
        select(
            LlmCall.service.label("service"),
            LlmCall.model.label("model"),
            func.count(LlmCall.id).label("calls"),
            func.coalesce(func.sum(LlmCall.total_tokens), 0).label("total_tokens"),
            func.coalesce(func.sum(LlmCall.total_cost), 0).label("total_cost"),
        )
        .where(*conds)
        .group_by(LlmCall.service, LlmCall.model)
        .order_by(
            func.coalesce(func.sum(LlmCall.total_cost), 0).desc(), func.count(LlmCall.id).desc()
        )
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    return [
        {
            "service": str(row.service),
            "model": str(row.model),
            "calls": int(row.calls or 0),
            "total_tokens": int(row.total_tokens or 0),
            "total_cost": float(row.total_cost or 0),
        }
        for row in rows
    ]


async def sum_server_cost_since(
    session: AsyncSession,
    *,
    since: datetime,
    tenant_id: uuid.UUID | None = None,
) -> float:
    """汇总 ``since`` 以来平台 Key（``key_source='server'``）成功调用的累计成本。"""
    conds: list[Any] = [
        LlmCall.created_at >= since,
        LlmCall.status == "success",
        LlmCall.key_source == "server",
    ]
    if tenant_id is not None:
        conds.append(LlmCall.tenant_id == tenant_id)
    val = await session.scalar(select(func.coalesce(func.sum(LlmCall.total_cost), 0)).where(*conds))
    return float(val or 0)


__all__ = [
    "aggregate_by_model",
    "aggregate_daily",
    "aggregate_totals",
    "sum_server_cost_since",
]
