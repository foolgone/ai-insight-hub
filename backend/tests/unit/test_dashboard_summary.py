"""P2-7 Dashboard 聚合接口与 P2-2 RagEvaluationRun.dataset_id 索引单元测试。"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.models.rag_evaluation import RagEvaluationRun
from app.services import dashboard_service


def test_rag_evaluation_run_declares_dataset_id_index() -> None:
    index_names = {idx.name for idx in RagEvaluationRun.__table__.indexes}
    assert "idx_rag_evaluation_runs_dataset_id" in index_names


@pytest.mark.asyncio
async def test_dashboard_summary_without_datasource_zero_fills_trend() -> None:
    user = SimpleNamespace(id=uuid.uuid4(), tenant_id=uuid.uuid4(), role="user")
    today = datetime.now(timezone.utc).replace(
        tzinfo=None, hour=0, minute=0, second=0, microsecond=0
    )
    today_key = today.strftime("%Y-%m-%d")
    yesterday_key = (today - timedelta(days=1)).strftime("%Y-%m-%d")

    fake_task = SimpleNamespace(
        id=uuid.uuid4(),
        task_type="clean",
        status="completed",
        progress=100,
        datasource_id=None,
        created_at=today,
        completed_at=today,
    )

    with (
        patch.object(
            dashboard_service.dashboard_repo, "count_datasources", AsyncMock(return_value=3)
        ),
        patch.object(dashboard_service.dashboard_repo, "count_tasks", AsyncMock(return_value=12)),
        patch.object(
            dashboard_service.dashboard_repo,
            "task_trend_by_day",
            AsyncMock(return_value={today_key: 4, yesterday_key: 2}),
        ),
        patch.object(
            dashboard_service.dashboard_repo, "recent_tasks", AsyncMock(return_value=[fake_task])
        ),
    ):
        summary = await dashboard_service.get_summary(
            SimpleNamespace(), user=user, datasource_id=None, days=7
        )

    assert summary.counts.datasources == 3
    assert summary.counts.tasks == 12
    assert summary.counts.knowledge == 0
    assert summary.counts.reports == 0
    assert [item.key for item in summary.quality_distribution] == [
        "excellent",
        "good",
        "fair",
        "poor",
    ]
    assert all(item.value == 0 for item in summary.quality_distribution)
    assert len(summary.trend) == 7
    assert summary.trend[-1].date == today_key
    assert summary.trend[-1].value == 4
    assert summary.trend[-2].date == yesterday_key
    assert summary.trend[-2].value == 2
    assert summary.trend[0].value == 0
    assert len(summary.recent_tasks) == 1


@pytest.mark.asyncio
async def test_dashboard_summary_with_datasource_validates_owner_and_aggregates() -> None:
    user = SimpleNamespace(id=uuid.uuid4(), tenant_id=uuid.uuid4(), role="user")
    ds_id = uuid.uuid4()

    with (
        patch.object(
            dashboard_service.datasource_service, "get", AsyncMock(return_value=object())
        ) as get_ds,
        patch.object(
            dashboard_service.dashboard_repo, "count_datasources", AsyncMock(return_value=2)
        ),
        patch.object(dashboard_service.dashboard_repo, "count_tasks", AsyncMock(return_value=5)),
        patch.object(
            dashboard_service.dashboard_repo, "count_knowledge", AsyncMock(return_value=18)
        ),
        patch.object(dashboard_service.dashboard_repo, "count_reports", AsyncMock(return_value=4)),
        patch.object(
            dashboard_service.dashboard_repo,
            "quality_distribution",
            AsyncMock(return_value={"excellent": 10, "good": 6, "fair": 2, "poor": 1}),
        ),
        patch.object(
            dashboard_service.dashboard_repo, "task_trend_by_day", AsyncMock(return_value={})
        ),
        patch.object(dashboard_service.dashboard_repo, "recent_tasks", AsyncMock(return_value=[])),
    ):
        summary = await dashboard_service.get_summary(
            SimpleNamespace(), user=user, datasource_id=ds_id, days=7
        )

    get_ds.assert_awaited_once()
    assert summary.counts.knowledge == 18
    assert summary.counts.reports == 4
    assert {item.key: item.value for item in summary.quality_distribution} == {
        "excellent": 10,
        "good": 6,
        "fair": 2,
        "poor": 1,
    }
