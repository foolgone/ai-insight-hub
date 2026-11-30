"""M4-A PR-4b 单元测试：审计脱敏、高/低风险分层、Outbox 投递退避、30 天清理与迁移契约。"""
from __future__ import annotations

import importlib.util
import pathlib
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.celery import celery_app
from app.repositories import audit_log as audit_log_repo
from app.services import audit_service


class _FakeSession:
    """支持 ``begin_nested()`` SAVEPOINT 语义的轻量测试 session。"""

    def __init__(self) -> None:
        self.nested_enters = 0
        self.nested_rollbacks = 0

    @asynccontextmanager
    async def begin_nested(self) -> Any:
        self.nested_enters += 1
        try:
            yield self
        except Exception:
            self.nested_rollbacks += 1
            raise


def test_sanitize_audit_payload_redacts_sensitive_keys() -> None:
    uid = uuid.uuid4()
    ts = datetime(2026, 11, 30, 12, 0, 0)
    raw = {
        "provider": "openai",
        "api_key": "sk-live-secret",
        "Authorization": "Bearer abc",
        "nested": {
            "user_password": "p@ss",
            "access_token": "tok-1",
            "safe_field": "ok",
        },
        "items": [{"private_key": "-----BEGIN", "name": "k1"}],
        "id": uid,
        "at": ts,
    }
    clean = audit_log_repo.sanitize_audit_payload(raw)
    assert clean is not None
    assert clean["provider"] == "openai"
    assert clean["api_key"] == "[REDACTED]"
    assert clean["Authorization"] == "[REDACTED]"
    assert clean["nested"]["user_password"] == "[REDACTED]"
    assert clean["nested"]["access_token"] == "[REDACTED]"
    assert clean["nested"]["safe_field"] == "ok"
    assert clean["items"][0]["private_key"] == "[REDACTED]"
    assert clean["items"][0]["name"] == "k1"
    assert clean["id"] == str(uid)
    assert clean["at"] == ts.isoformat()


@pytest.mark.asyncio
async def test_high_risk_propagates_failure_to_rollback_business_tx(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _FakeSession()
    monkeypatch.setattr(
        audit_log_repo,
        "enqueue_outbox",
        AsyncMock(side_effect=RuntimeError("db down")),
    )
    with pytest.raises(RuntimeError, match="db down"):
        await audit_service.record_high_risk(
            session,  # type: ignore[arg-type]
            action="data.delete",
            resource_type="datasource",
            tenant_id=uuid.uuid4(),
        )


@pytest.mark.asyncio
async def test_low_risk_uses_savepoint_and_swallows_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _FakeSession()
    monkeypatch.setattr(
        audit_log_repo,
        "add_audit_log",
        AsyncMock(side_effect=RuntimeError("disk full")),
    )
    res = await audit_service.record_low_risk(
        session,  # type: ignore[arg-type]
        action="login.success",
        resource_type="user",
        tenant_id=uuid.uuid4(),
    )
    assert res is None
    assert session.nested_enters == 1
    assert session.nested_rollbacks == 1


@pytest.mark.asyncio
async def test_dispatch_outbox_batch_idempotent_and_backoff_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 11, 30, 12, 0, 0)
    row_ok = SimpleNamespace(
        id=1,
        event_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        action="credential.create",
        resource_type="llm_credential",
        resource_id=uuid.uuid4(),
        before=None,
        after={"provider": "openai"},
        details={},
        request_id="req-1",
        ip_address="127.0.0.1",
        user_agent="pytest",
        attempts=0,
    )
    row_fail = SimpleNamespace(
        id=2,
        event_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        action="data.delete",
        resource_type="datasource",
        resource_id=uuid.uuid4(),
        before={"id": "x"},
        after=None,
        details={},
        request_id="req-2",
        ip_address=None,
        user_agent=None,
        attempts=1,
    )
    row_dup = SimpleNamespace(
        id=3,
        event_id=uuid.uuid4(),
        user_id=None,
        tenant_id=uuid.uuid4(),
        action="run.recovered_stale",
        resource_type="rag_evaluation_run",
        resource_id=uuid.uuid4(),
        before=None,
        after=None,
        details={},
        request_id=None,
        ip_address=None,
        user_agent=None,
        attempts=0,
    )

    session = _FakeSession()
    monkeypatch.setattr(
        audit_log_repo,
        "fetch_pending_outbox",
        AsyncMock(return_value=[row_ok, row_fail, row_dup]),
    )

    async def _fake_insert(_session: Any, *, event_id: uuid.UUID, **_kwargs: Any) -> bool:
        if event_id == row_fail.event_id:
            raise RuntimeError("transient error")
        if event_id == row_dup.event_id:
            return False  # ON CONFLICT DO NOTHING 幂等忽略
        return True

    delivered_mock = AsyncMock()
    retry_mock = AsyncMock()
    monkeypatch.setattr(audit_log_repo, "insert_audit_idempotent", _fake_insert)
    monkeypatch.setattr(audit_log_repo, "mark_outbox_delivered", delivered_mock)
    monkeypatch.setattr(audit_log_repo, "mark_outbox_retry", retry_mock)

    summary = await audit_service.dispatch_outbox_batch(
        session,  # type: ignore[arg-type]
        limit=100,
        now=now,
    )

    assert summary == {"fetched": 3, "delivered": 2, "failed": 1}
    assert delivered_mock.await_count == 2
    assert retry_mock.await_count == 1
    retry_kwargs = retry_mock.await_args.kwargs
    assert retry_kwargs["outbox_id"] == 2
    assert retry_kwargs["attempts"] == 2
    # 第 2 次失败退避 30 秒
    assert retry_kwargs["next_attempt_at"] == now + timedelta(seconds=30)


def test_compute_next_backoff_schedule() -> None:
    assert audit_service.compute_next_backoff_seconds(1) == 5
    assert audit_service.compute_next_backoff_seconds(2) == 30
    assert audit_service.compute_next_backoff_seconds(3) == 300
    assert audit_service.compute_next_backoff_seconds(10) == 300


@pytest.mark.asyncio
async def test_purge_delivered_outbox_only_records_cleanup_when_deleted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 11, 30, 12, 0, 0)
    session = _FakeSession()

    purge_mock = AsyncMock(return_value=12)
    low_risk_mock = AsyncMock(return_value=MagicMock())
    monkeypatch.setattr(audit_log_repo, "purge_delivered_outbox", purge_mock)
    monkeypatch.setattr(audit_service, "record_low_risk", low_risk_mock)

    res = await audit_service.purge_delivered_outbox(
        session,  # type: ignore[arg-type]
        retention_days=30,
        now=now,
    )
    assert res == {"purged": 12, "retention_days": 30}
    assert purge_mock.await_args.kwargs["cutoff"] == now - timedelta(days=30)
    assert low_risk_mock.await_count == 1
    assert low_risk_mock.await_args.kwargs["action"] == "audit.cleanup"

    # 无记录可清理时不写 audit.cleanup
    low_risk_mock.reset_mock()
    monkeypatch.setattr(audit_log_repo, "purge_delivered_outbox", AsyncMock(return_value=0))
    res_zero = await audit_service.purge_delivered_outbox(
        session,  # type: ignore[arg-type]
        retention_days=30,
        now=now,
    )
    assert res_zero == {"purged": 0, "retention_days": 30}
    assert low_risk_mock.await_count == 0


def test_migration_026_append_only_trigger_and_beat_schedule() -> None:
    mig_path = (
        pathlib.Path(__file__).resolve().parents[2]
        / "migrations"
        / "versions"
        / "20261130_2355_d4e7a9c2f1b8_026_audit_outbox_and_append_only.py"
    )
    assert mig_path.exists()
    source = mig_path.read_text(encoding="utf-8")
    assert "trg_audit_logs_append_only" in source
    assert "BEFORE UPDATE OR DELETE ON audit_logs" in source
    assert "audit_logs is append-only" in source

    spec = importlib.util.spec_from_file_location("mig_026", mig_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.down_revision == "b8d3e6f1a2c9"

    beat = celery_app.conf.beat_schedule
    assert beat["dispatch-audit-outbox"]["task"] == "tasks.dispatch_audit_outbox"
    assert beat["dispatch-audit-outbox"]["schedule"] == 5.0
    assert beat["purge-audit-outbox"]["task"] == "tasks.purge_audit_outbox"
