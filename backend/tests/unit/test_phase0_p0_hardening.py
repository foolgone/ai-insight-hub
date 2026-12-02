"""Phase 0（P0-1 ~ P0-4）安全与可靠性阻断修复单元测试。"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.composition import enqueue
from app.core.config import Settings
from app.core.pagination import PaginationParams
from app.repositories import rag_evaluation as rag_eval_repo
from app.services.rag.weknora import WeKnoraAdapter, WeKnoraError, _safe_path_id


# --------------------------------------------------------------------------- P0-1


@pytest.mark.asyncio
async def test_rag_eval_list_runs_applies_tenant_filter(monkeypatch):
    captured: dict[str, str] = {}

    async def fake_paginate(session, stmt, params, *, sortable):
        captured["sql"] = str(stmt)
        return [], SimpleNamespace(page=1, limit=10, total=0, pages=0)

    monkeypatch.setattr(rag_eval_repo, "paginate", fake_paginate)
    tenant_id = uuid.uuid4()
    await rag_eval_repo.list_runs(
        AsyncMock(),
        user_id=None,
        tenant_id=tenant_id,
        dataset_id=None,
        dataset_version_id=None,
        status=None,
        execution_mode=None,
        adapter=None,
        parent_run_id=None,
        params=PaginationParams(page=1, limit=10),
    )
    assert "rag_evaluation_runs.tenant_id" in captured["sql"]


@pytest.mark.asyncio
async def test_rag_eval_list_runs_for_summary_applies_tenant_filter():
    captured: dict[str, str] = {}

    class _Scalars:
        def all(self):
            return []

    class _Result:
        def scalars(self):
            return _Scalars()

    async def fake_execute(stmt):
        captured["sql"] = str(stmt)
        return _Result()

    session = AsyncMock()
    session.execute = fake_execute
    await rag_eval_repo.list_runs_for_summary(
        session,
        user_id=None,
        tenant_id=uuid.uuid4(),
        execution_mode=None,
        adapter=None,
    )
    assert "rag_evaluation_runs.tenant_id" in captured["sql"]


# --------------------------------------------------------------------------- P0-2


@pytest.mark.parametrize(
    "bad_id",
    ["../../admin/keys#", "kb/1", "kb?x=1", "kb 1", "", "a" * 129],
)
def test_weknora_safe_path_id_rejects_traversal(bad_id: str):
    with pytest.raises(WeKnoraError):
        _safe_path_id(bad_id, field_name="knowledge_base_id")


def test_weknora_safe_path_id_accepts_valid_id():
    assert _safe_path_id("kb_prod-01", field_name="knowledge_base_id") == "kb_prod-01"


@pytest.mark.asyncio
async def test_weknora_retrieve_rejects_malicious_kb_id_before_http():
    client = AsyncMock()
    adapter = WeKnoraAdapter(
        base_url="https://weknora.example.com",
        api_key="secret",
        kb_id="kb_default",
        client=client,
    )
    with pytest.raises(WeKnoraError, match="knowledge_base_id"):
        await adapter.retrieve("退款", config={"knowledge_base_id": "../../admin/users#"})
    client.request.assert_not_called()


@pytest.mark.asyncio
async def test_weknora_query_rejects_malicious_agent_id_before_http():
    client = AsyncMock()
    adapter = WeKnoraAdapter(
        base_url="https://weknora.example.com",
        api_key="secret",
        agent_id="agent_default",
        client=client,
    )
    with pytest.raises(WeKnoraError, match="agent_id"):
        await adapter.query("退款", config={"agent_id": "../evil"})
    client.request.assert_not_called()


# --------------------------------------------------------------------------- P0-3


def test_settings_production_rejects_insecure_defaults():
    with pytest.raises(ValidationError) as exc:
        Settings(
            _env_file=None,
            ENVIRONMENT="production",
            DEBUG=True,
            AUTH_COOKIE_SECURE=False,
            JWT_SECRET_KEY="your-jwt-secret-key-change-this",
            MINIO_ACCESS_KEY="minioadmin",
            MINIO_SECRET_KEY="minioadmin",
        )
    msg = str(exc.value)
    assert "JWT_SECRET_KEY" in msg
    assert "DEBUG" in msg
    assert "AUTH_COOKIE_SECURE" in msg
    assert "MINIO_ACCESS_KEY" in msg


def test_settings_production_accepts_hardened_config():
    cfg = Settings(
        _env_file=None,
        ENVIRONMENT="production",
        DEBUG=False,
        AUTH_COOKIE_SECURE=True,
        JWT_SECRET_KEY="s" * 40,
        MINIO_ACCESS_KEY="prod-key",
        MINIO_SECRET_KEY="prod-secret-value",
    )
    assert cfg.ENVIRONMENT == "production"
    assert cfg.DEBUG is False


def test_settings_development_allows_defaults():
    cfg = Settings(_env_file=None, ENVIRONMENT="development")
    assert cfg.DEBUG is True


# --------------------------------------------------------------------------- P0-4


@pytest.mark.asyncio
async def test_commit_and_dispatch_commits_before_enqueue():
    events: list[str] = []
    session = AsyncMock()

    async def fake_commit():
        events.append("commit")

    async def fake_refresh(obj):
        events.append(f"refresh:{obj.id}")

    session.commit = fake_commit
    session.refresh = fake_refresh

    task = SimpleNamespace(id=uuid.uuid4(), status="pending", celery_task_id=None)

    def fake_enqueue(tid: str) -> str:
        events.append(f"enqueue:{tid}")
        return "celery-123"

    await enqueue.commit_and_dispatch(session, task, fake_enqueue)

    assert events[0] == "commit"
    assert events[1] == f"enqueue:{task.id}"
    assert events[2] == "commit"
    assert events[3] == f"refresh:{task.id}"
    assert task.celery_task_id == "celery-123"


@pytest.mark.asyncio
async def test_commit_and_dispatch_marks_failed_on_broker_error():
    session = AsyncMock()
    task = SimpleNamespace(id=uuid.uuid4(), status="pending", error_message=None)
    report = SimpleNamespace(id=uuid.uuid4(), status="generating", error_message=None)

    def broken_enqueue(_tid: str) -> str:
        raise RuntimeError("redis connection refused")

    with pytest.raises(RuntimeError, match="redis connection refused"):
        await enqueue.commit_and_dispatch(
            session,
            task,
            broken_enqueue,
            dispatch_id=str(report.id),
            extra_targets=(report,),
        )

    assert task.status == "failed"
    assert "enqueue_failed" in (task.error_message or "")
    assert report.status == "failed"
    assert session.commit.await_count == 2
