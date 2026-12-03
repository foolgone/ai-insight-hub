"""P2-1 核心仓储与 API 层禁止直写 SQL 约束单元测试。"""
from __future__ import annotations

import pathlib
import re
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.repositories import task as task_repo
from app.repositories import user as user_repo


def test_api_layer_has_no_direct_sqlalchemy_select() -> None:
    """守门：app/api 下禁止直接 import 或调用 sqlalchemy.select。"""
    api_dir = pathlib.Path(__file__).resolve().parents[2] / "app" / "api"
    pattern = re.compile(r"from sqlalchemy import.*\bselect\b|sqlalchemy\.select\(")
    offenders: list[str] = []
    for py_file in sorted(api_dir.rglob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        if pattern.search(text):
            offenders.append(str(py_file.relative_to(api_dir)))
    assert offenders == [], f"api 层不应直写 sqlalchemy.select：{offenders}"


@pytest.mark.asyncio
async def test_task_repo_get_by_ids_short_circuits_empty() -> None:
    session = SimpleNamespace(execute=AsyncMock())
    assert await task_repo.get_by_ids(session, []) == {}
    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_task_repo_get_by_ids_maps_by_id() -> None:
    t1 = SimpleNamespace(id=uuid.uuid4())
    t2 = SimpleNamespace(id=uuid.uuid4())
    result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [t1, t2]))
    session = SimpleNamespace(execute=AsyncMock(return_value=result))

    mapping = await task_repo.get_by_ids(session, [t1.id, t2.id])
    assert mapping == {t1.id: t1, t2.id: t2}
    session.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_user_repo_get_active_by_email_executes_query() -> None:
    fake_user = SimpleNamespace(id=uuid.uuid4(), email="a@example.com")
    result = SimpleNamespace(scalar_one_or_none=lambda: fake_user)
    session = SimpleNamespace(execute=AsyncMock(return_value=result))

    found = await user_repo.get_active_by_email(session, "a@example.com")
    assert found is fake_user
    session.execute.assert_awaited_once()
