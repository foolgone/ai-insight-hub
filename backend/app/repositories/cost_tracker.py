"""LLM 调用成本仓储（B-306；``llm_calls`` 唯一写入口，幂等 upsert）。

原位于 ``app/core/cost_tracker.py``，迁入仓储层以清零 ``core → models`` 分层欠账。
纯定价与成本计算留在 ``app/core/cost_tracker.py``。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cost_tracker import CostBreakdown, _COST_QUANT, _DEFAULT_SERVICE, compute_cost
from app.core.llm import LLMResponse, LLMUsage
from app.core.metrics import record_llm_call
from app.models import LlmCall


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _day_start(now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    return current.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)


class CostTracker:
    """``llm_calls`` 的唯一写入口。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def idempotency_key(
        task_id: uuid.UUID | str | None,
        attempt: int,
        *,
        scope: str | None = None,
    ) -> str:
        """幂等键：``{task_id}:{scope}:{attempt}``；无 ``scope`` 时保持旧格式。

        ``attempt`` 由 ``async_retry`` 提供，每次 Agent 调用都从 0 起，
        单靠它无法区分「同一任务内的多次调用」，必须由调用方给出 ``scope``。
        """
        if scope:
            return f"{task_id or 'adhoc'}:{scope}:{attempt}"
        return f"{task_id or 'adhoc'}:{attempt}"

    async def track(
        self,
        *,
        response: LLMResponse,
        service: str = _DEFAULT_SERVICE,
        task_id: uuid.UUID | str | None = None,
        attempt: int = 0,
        scope: str | None = None,
        user_id: uuid.UUID | None = None,
        datasource_id: uuid.UUID | None = None,
        agent_name: str | None = None,
        agent_version: str | None = None,
        key_source: str = "server",
    ) -> LlmCall:
        """写入一次成功的 LLM 调用（幂等 upsert）。"""
        usage = response.usage
        breakdown = compute_cost(usage)
        # P1-11：临时调用（无 task_id 且无 scope）分配唯一 scope，避免 adhoc:0 互相覆盖丢失成本
        effective_scope = scope or (f"call:{uuid.uuid4().hex}" if task_id is None else None)
        key = self.idempotency_key(task_id, attempt, scope=effective_scope)
        values: dict[str, Any] = {
            "id": uuid.uuid4(),
            "user_id": user_id,
            "datasource_id": datasource_id,
            "task_id": uuid.UUID(str(task_id)) if task_id else None,
            "attempt": attempt,
            "idempotency_key": key,
            "service": service,
            "model": response.model,
            "agent_name": agent_name,
            "agent_version": agent_version,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "total_tokens": usage.total_tokens,
            "input_cost": breakdown.input_cost,
            "output_cost": breakdown.output_cost,
            "total_cost": breakdown.total_cost,
            "duration": round(response.latency_ms / 1000, 6),
            "status": "success",
            "error_type": None,
            "error_message": None,
            "key_source": key_source,
        }
        row = await self._upsert(values)
        record_llm_call(
            model=response.model,
            agent_name=agent_name or "unknown",
            status="success",
            duration_seconds=response.latency_ms / 1000,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=float(breakdown.total_cost),
        )
        return row

    async def record_failure(
        self,
        *,
        error: BaseException,
        model: str,
        service: str = _DEFAULT_SERVICE,
        task_id: uuid.UUID | str | None = None,
        attempt: int = 0,
        scope: str | None = None,
        user_id: uuid.UUID | None = None,
        datasource_id: uuid.UUID | None = None,
        agent_name: str | None = None,
        agent_version: str | None = None,
        duration_seconds: float | None = None,
        key_source: str = "server",
        usage: LLMUsage | None = None,
    ) -> LlmCall:
        """把失败写回同一幂等键对应的行（D-03：按 task_id + scope + 真实 attempt 回写）。"""
        zero = Decimal("0").quantize(_COST_QUANT)
        if usage is not None and (usage.input_tokens or usage.output_tokens):
            breakdown = compute_cost(usage)
        else:
            breakdown = CostBreakdown(input_cost=zero, output_cost=zero, total_cost=zero)
        tokens = usage or LLMUsage(input_tokens=0, output_tokens=0)
        key = self.idempotency_key(task_id, attempt, scope=scope)
        values: dict[str, Any] = {
            "id": uuid.uuid4(),
            "user_id": user_id,
            "datasource_id": datasource_id,
            "task_id": uuid.UUID(str(task_id)) if task_id else None,
            "attempt": attempt,
            "idempotency_key": key,
            "service": service,
            "model": model,
            "agent_name": agent_name,
            "agent_version": agent_version,
            "input_tokens": tokens.input_tokens,
            "output_tokens": tokens.output_tokens,
            "total_tokens": tokens.total_tokens,
            "input_cost": breakdown.input_cost,
            "output_cost": breakdown.output_cost,
            "total_cost": breakdown.total_cost,
            "duration": duration_seconds,
            "status": "failed",
            "error_type": type(error).__name__,
            "error_message": str(error)[:1000],
            "key_source": key_source,
        }
        row = await self._upsert(values)
        record_llm_call(
            model=model,
            agent_name=agent_name or "unknown",
            status="failed",
            duration_seconds=duration_seconds or 0.0,
        )
        return row

    async def _upsert(self, values: dict[str, Any]) -> LlmCall:
        update_fields = [
            "model",
            "agent_name",
            "agent_version",
            "input_tokens",
            "output_tokens",
            "total_tokens",
            "input_cost",
            "output_cost",
            "total_cost",
            "duration",
            "status",
            "error_type",
            "error_message",
            "key_source",
        ]
        stmt: Any = pg_insert(LlmCall).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=["idempotency_key"],
            set_={field: values[field] for field in update_fields},
        ).returning(LlmCall)
        row = (await self._session.execute(stmt)).scalar_one()
        await self._session.flush()
        return row

    async def get_daily_cost(
        self,
        *,
        user_id: uuid.UUID | None = None,
        now: datetime | None = None,
        only_server_key: bool = True,
    ) -> Decimal:
        """当日（UTC）全部已计费调用成本合计（含已扣费的失败/修复调用，P1-11）。"""
        stmt = select(func.coalesce(func.sum(LlmCall.total_cost), 0)).where(
            LlmCall.created_at >= _day_start(now),
        )
        if only_server_key:
            stmt = stmt.where(LlmCall.key_source == "server")
        if user_id is not None:
            stmt = stmt.where(LlmCall.user_id == user_id)
        value = await self._session.scalar(stmt)
        return Decimal(str(value or 0)).quantize(_COST_QUANT)

    async def get_usage_stats(
        self, *, days: int = 7, user_id: uuid.UUID | None = None
    ) -> dict[str, Any]:
        """近 N 天用量统计（调用数 / token / 成本 / 按模型）。"""
        since = _utc_now_naive() - timedelta(days=days)
        base_filters = [LlmCall.created_at >= since, LlmCall.status == "success"]
        if user_id is not None:
            base_filters.append(LlmCall.user_id == user_id)

        totals = (
            await self._session.execute(
                select(
                    func.count().label("calls"),
                    func.coalesce(func.sum(LlmCall.total_tokens), 0).label("tokens"),
                    func.coalesce(func.sum(LlmCall.total_cost), 0).label("cost"),
                ).where(*base_filters)
            )
        ).one()

        by_model_rows = (
            await self._session.execute(
                select(
                    LlmCall.model,
                    func.count().label("calls"),
                    func.coalesce(func.sum(LlmCall.total_cost), 0).label("cost"),
                )
                .where(*base_filters)
                .group_by(LlmCall.model)
            )
        ).all()

        return {
            "days": days,
            "calls": int(totals.calls or 0),
            "total_tokens": int(totals.tokens or 0),
            "total_cost": str(Decimal(str(totals.cost or 0)).quantize(_COST_QUANT)),
            "by_model": {
                str(row.model): {
                    "calls": int(row.calls or 0),
                    "cost": str(Decimal(str(row.cost or 0)).quantize(_COST_QUANT)),
                }
                for row in by_model_rows
            },
        }


__all__ = ["CostTracker"]
