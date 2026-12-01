"""P2-4 LLM 成本与 Token 用量汇总服务单测。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.repositories import llm_calls as llm_calls_repo
from app.services import cost_service


@pytest.mark.asyncio
async def test_cost_summary_fills_missing_days_and_scopes_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = uuid.uuid4()
    user_id = uuid.uuid4()
    regular_user = SimpleNamespace(id=user_id, role="user", tenant_id=tenant_id)
    now = datetime(2026, 11, 30, 14, 0, 0, tzinfo=timezone.utc)

    monkeypatch.setattr(cost_service, "tenant_scope", lambda _u: tenant_id)
    totals_mock = AsyncMock(
        return_value={
            "total_calls": 10,
            "success_calls": 9,
            "failed_calls": 1,
            "input_tokens": 12000,
            "output_tokens": 3000,
            "total_tokens": 15000,
            "total_cost": 0.42,
            "server_calls": 7,
            "server_cost": 0.30,
            "user_calls": 3,
            "user_cost": 0.12,
        }
    )
    daily_mock = AsyncMock(
        return_value=[
            {
                "date": "2026-11-30",
                "calls": 10,
                "input_tokens": 12000,
                "output_tokens": 3000,
                "total_tokens": 15000,
                "total_cost": 0.42,
            }
        ]
    )
    model_mock = AsyncMock(
        return_value=[
            {
                "service": "dashscope",
                "model": "qwen-max",
                "calls": 10,
                "total_tokens": 15000,
                "total_cost": 0.42,
            }
        ]
    )
    monkeypatch.setattr(llm_calls_repo, "aggregate_totals", totals_mock)
    monkeypatch.setattr(llm_calls_repo, "aggregate_daily", daily_mock)
    monkeypatch.setattr(llm_calls_repo, "aggregate_by_model", model_mock)
    monkeypatch.setattr(llm_calls_repo, "sum_server_cost_since", AsyncMock(return_value=12.5))

    summary = await cost_service.get_llm_cost_summary(
        None,  # type: ignore[arg-type]
        user=regular_user,  # type: ignore[arg-type]
        days=7,
        now=now,
    )

    assert summary.days == 7
    assert summary.total_calls == 10
    assert summary.success_calls == 9
    assert summary.failed_calls == 1
    assert summary.today_cost == pytest.approx(0.42)
    assert len(summary.daily) == 7
    assert summary.daily[0].date == "2026-11-24"
    assert summary.daily[0].calls == 0
    assert summary.daily[-1].date == "2026-11-30"
    assert summary.daily[-1].calls == 10
    assert summary.key_source.server_calls == 7
    assert summary.key_source.user_calls == 3
    assert summary.by_model[0].model == "qwen-max"
    # 普通用户必须同时限定 tenant_id 和 user_id
    assert totals_mock.await_args.kwargs["tenant_id"] == tenant_id
    assert totals_mock.await_args.kwargs["user_id"] == user_id


@pytest.mark.asyncio
async def test_cost_summary_admin_sees_whole_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = uuid.uuid4()
    admin_user = SimpleNamespace(id=uuid.uuid4(), role="tenant_admin", tenant_id=tenant_id)
    now = datetime(2026, 11, 30, 14, 0, 0, tzinfo=timezone.utc)

    monkeypatch.setattr(cost_service, "tenant_scope", lambda _u: tenant_id)
    totals_mock = AsyncMock(
        return_value={
            "total_calls": 0,
            "success_calls": 0,
            "failed_calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "total_cost": 0.0,
            "server_calls": 0,
            "server_cost": 0.0,
            "user_calls": 0,
            "user_cost": 0.0,
        }
    )
    monkeypatch.setattr(llm_calls_repo, "aggregate_totals", totals_mock)
    monkeypatch.setattr(llm_calls_repo, "aggregate_daily", AsyncMock(return_value=[]))
    monkeypatch.setattr(llm_calls_repo, "aggregate_by_model", AsyncMock(return_value=[]))
    monkeypatch.setattr(llm_calls_repo, "sum_server_cost_since", AsyncMock(return_value=0.0))

    summary = await cost_service.get_llm_cost_summary(
        None,  # type: ignore[arg-type]
        user=admin_user,  # type: ignore[arg-type]
        days=30,
        now=now,
    )
    assert summary.days == 30
    assert len(summary.daily) == 30
    assert totals_mock.await_args.kwargs["tenant_id"] == tenant_id
    assert totals_mock.await_args.kwargs["user_id"] is None


@pytest.mark.asyncio
async def test_assert_budget_available_blocks_when_monthly_exceeded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import settings
    from app.core.exceptions import InsufficientCreditsError

    tenant_id = uuid.uuid4()
    user = SimpleNamespace(id=uuid.uuid4(), role="user", tenant_id=tenant_id)
    monkeypatch.setattr(cost_service, "tenant_scope", lambda _u: tenant_id)
    monkeypatch.setattr(settings, "MONTHLY_COST_LIMIT", 100.0)
    monkeypatch.setattr(llm_calls_repo, "sum_server_cost_since", AsyncMock(return_value=105.0))

    with pytest.raises(InsufficientCreditsError, match="Monthly cost budget exhausted"):
        await cost_service.assert_budget_available(
            None,  # type: ignore[arg-type]
            user=user,  # type: ignore[arg-type]
        )


def test_validate_pricing_config_reports_status(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "LLM_PRICE_INPUT_PER_MTOK", 2.0)
    monkeypatch.setattr(settings, "LLM_PRICE_OUTPUT_PER_MTOK", 8.0)
    info = cost_service.validate_pricing_config()
    assert info["pricing_configured"] is True
    assert info["pricing_version"] == settings.LLM_PRICING_VERSION
