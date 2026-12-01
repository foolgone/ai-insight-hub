"""M4-A PR-4a：后台任务显式 tenant context、stale recovery 租户谓词与平台级语义单测。"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.config import settings
from app.services import rag_evaluation_service
from app.tasks import cost_monitor


class _FakeLock:
    def __init__(self, acquired: bool = True) -> None:
        self._acquired = acquired
        self.released = False

    async def acquire(self) -> bool:
        return self._acquired

    async def release(self) -> None:
        self.released = True


async def test_recover_stale_runs_uses_explicit_tenant_predicate_for_a_and_b(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_a = uuid.uuid4()
    tenant_b = uuid.uuid4()
    now = datetime(2026, 11, 30, 12, 0, 0)
    stale_time = now - timedelta(seconds=settings.RAG_EVAL_STALE_SECONDS + 60)

    run_a = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        status="running",
        last_heartbeat_at=stale_time,
    )
    run_b = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=tenant_b,
        user_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        status="running",
        last_heartbeat_at=stale_time,
    )

    run_updates: list[tuple[uuid.UUID, uuid.UUID]] = []
    task_updates: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def fake_mark_run(_session, *, run_id, tenant_id, cutoff, completed_at):
        run_updates.append((run_id, tenant_id))
        return 1

    async def fake_mark_task(_session, *, task_id, tenant_id, completed_at):
        task_updates.append((task_id, tenant_id))
        return 1

    monkeypatch.setattr(settings, "TENANT_ENFORCEMENT_ENABLED", True)
    monkeypatch.setattr(
        rag_evaluation_service.repo,
        "list_stale_runs",
        AsyncMock(return_value=[run_a, run_b]),
    )
    monkeypatch.setattr(rag_evaluation_service.AdvisoryLock, "for_run", lambda _id: _FakeLock(True))
    monkeypatch.setattr(rag_evaluation_service.repo, "mark_stale_run_failed", fake_mark_run)
    monkeypatch.setattr(rag_evaluation_service.repo, "mark_stale_task_failed", fake_mark_task)

    session = AsyncMock()
    recovered = await rag_evaluation_service.recover_stale_runs(session, now=now)

    assert recovered == 2
    assert run_updates == [(run_a.id, tenant_a), (run_b.id, tenant_b)]
    assert task_updates == [(run_a.task_id, tenant_a), (run_b.task_id, tenant_b)]
    assert session.flush.await_count >= 1


async def test_recover_stale_runs_skips_task_when_tenant_predicate_matches_zero_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_a = uuid.uuid4()
    now = datetime(2026, 11, 30, 12, 0, 0)
    run_a = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        status="running",
        last_heartbeat_at=now - timedelta(hours=2),
    )

    mark_task = AsyncMock()
    monkeypatch.setattr(
        rag_evaluation_service.repo, "list_stale_runs", AsyncMock(return_value=[run_a])
    )
    monkeypatch.setattr(rag_evaluation_service.AdvisoryLock, "for_run", lambda _id: _FakeLock(True))
    monkeypatch.setattr(
        rag_evaluation_service.repo, "mark_stale_run_failed", AsyncMock(return_value=0)
    )
    monkeypatch.setattr(rag_evaluation_service.repo, "mark_stale_task_failed", mark_task)

    recovered = await rag_evaluation_service.recover_stale_runs(AsyncMock(), now=now)
    assert recovered == 0
    mark_task.assert_not_awaited()


async def test_recover_stale_runs_isolates_single_run_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_a = uuid.uuid4()
    tenant_b = uuid.uuid4()
    now = datetime(2026, 11, 30, 12, 0, 0)
    run_a = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        status="running",
        last_heartbeat_at=now - timedelta(hours=2),
    )
    run_b = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=tenant_b,
        user_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        status="running",
        last_heartbeat_at=now - timedelta(hours=2),
    )

    async def fake_mark_run(_session, *, run_id, tenant_id, cutoff, completed_at):
        if run_id == run_a.id:
            raise RuntimeError("db glitch on tenant A")
        return 1

    monkeypatch.setattr(
        rag_evaluation_service.repo, "list_stale_runs", AsyncMock(return_value=[run_a, run_b])
    )
    monkeypatch.setattr(rag_evaluation_service.AdvisoryLock, "for_run", lambda _id: _FakeLock(True))
    monkeypatch.setattr(rag_evaluation_service.repo, "mark_stale_run_failed", fake_mark_run)
    monkeypatch.setattr(
        rag_evaluation_service.repo, "mark_stale_task_failed", AsyncMock(return_value=1)
    )

    recovered = await rag_evaluation_service.recover_stale_runs(AsyncMock(), now=now)
    assert recovered == 1


async def test_cost_monitor_marks_platform_scope_and_is_readonly() -> None:
    session = AsyncMock()
    session.scalar = AsyncMock(return_value=0)

    result = await cost_monitor.run_cost_monitor(session)
    assert result["scope"] == "platform"
    session.add.assert_not_called()
    session.delete.assert_not_called()
