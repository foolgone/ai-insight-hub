"""M4-A PR-4b 审计查询 API 与核心高/低风险埋点接线单测。"""
from __future__ import annotations

import uuid
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.pagination import PaginationParams
from app.repositories import audit_log as audit_log_repo
from app.schemas.base import Pagination
from app.services import audit_service, datasource_service


@pytest.mark.asyncio
async def test_list_audit_logs_scopes_to_current_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = uuid.uuid4()
    admin = SimpleNamespace(id=uuid.uuid4(), role="tenant_admin", tenant_id=tenant_id)
    monkeypatch.setattr(audit_service, "tenant_scope", lambda _u: tenant_id)

    row = SimpleNamespace(
        id=1,
        event_id=uuid.uuid4(),
        user_id=admin.id,
        tenant_id=tenant_id,
        action="data.delete",
        resource_type="datasource",
        resource_id=uuid.uuid4(),
        before={"name": "ds-a"},
        after=None,
        details={"force": False},
        request_id="req-1",
        ip_address="127.0.0.1",
        user_agent="pytest",
        created_at=datetime(2026, 12, 1, 10, 0, 0),
    )
    meta = Pagination(page=1, limit=20, total=1, pages=1, has_next=False, has_prev=False)
    repo_mock = AsyncMock(return_value=([row], meta))
    monkeypatch.setattr(audit_log_repo, "list_audit_logs", repo_mock)

    rows, pagination = await audit_service.list_audit_logs(
        None,  # type: ignore[arg-type]
        user=admin,  # type: ignore[arg-type]
        action="data.delete",
        resource_type="datasource",
        user_id=None,
        params=PaginationParams(page=1, limit=20),
    )

    assert len(rows) == 1
    assert pagination.total == 1
    assert repo_mock.await_args.kwargs["tenant_id"] == tenant_id
    assert repo_mock.await_args.kwargs["action"] == "data.delete"


@pytest.mark.asyncio
async def test_datasource_soft_delete_records_high_risk_audit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = uuid.uuid4()
    user = SimpleNamespace(id=uuid.uuid4(), role="tenant_admin", tenant_id=tenant_id)
    ds = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        user_id=user.id,
        name="客服测试源",
        status="active",
        deleted_at=None,
    )
    session = SimpleNamespace(flush=AsyncMock(), delete=AsyncMock())

    monkeypatch.setattr(datasource_service, "_get_or_404", AsyncMock(return_value=ds))
    high_risk_mock = AsyncMock()
    monkeypatch.setattr(audit_service, "record_high_risk", high_risk_mock)

    msg, count = await datasource_service.delete(
        session,  # type: ignore[arg-type]
        user=user,  # type: ignore[arg-type]
        datasource_id=ds.id,
        force=False,
    )

    assert "deleted" in msg.lower()
    assert count == 0
    assert ds.deleted_at is not None
    assert high_risk_mock.await_count == 1
    kwargs = high_risk_mock.await_args.kwargs
    assert kwargs["action"] == "data.delete"
    assert kwargs["resource_type"] == "datasource"
    assert kwargs["tenant_id"] == tenant_id
    assert kwargs["resource_id"] == ds.id
    assert kwargs["details"] == {"force": False}
