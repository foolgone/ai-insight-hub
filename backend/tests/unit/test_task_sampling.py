"""任务抽样试跑（sample_limit）单元测试（路线 B-2）。"""
from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.schemas.agents.cleaning import CleaningConfig as AgentCleaningConfig
from app.schemas.agents.evaluation import EvaluationConfig
from app.schemas.processing import CleaningConfig as ApiCleaningConfig
from app.services import cleaning_service, evaluation_service


def test_slice_text_sample_csv_keeps_header():
    csv_text = "id,user,ai\n1,u1,a1\n2,u2,a2\n3,u3,a3\n4,u4,a4"
    sliced = cleaning_service._slice_text_sample(csv_text, 2)
    assert sliced.splitlines() == ["id,user,ai", "1,u1,a1", "2,u2,a2"]


def test_slice_text_sample_json_array():
    raw = json.dumps([{"id": i} for i in range(10)], ensure_ascii=False)
    sliced = cleaning_service._slice_text_sample(raw, 3)
    parsed = json.loads(sliced)
    assert [item["id"] for item in parsed] == [0, 1, 2]


def test_slice_text_sample_plain_lines():
    text = "line1\n\nline2\nline3\nline4"
    sliced = cleaning_service._slice_text_sample(text, 2)
    assert sliced.splitlines() == ["line1", "line2"]


@pytest.mark.parametrize("cls", [ApiCleaningConfig, AgentCleaningConfig, EvaluationConfig])
def test_sample_limit_schema_bounds(cls):
    assert cls().sample_limit is None
    assert cls(sample_limit=20).sample_limit == 20
    with pytest.raises(ValidationError):
        cls(sample_limit=0)
    with pytest.raises(ValidationError):
        cls(sample_limit=501)


@pytest.mark.asyncio
async def test_evaluation_load_targets_respects_sample_limit(monkeypatch):
    captured: dict[str, object] = {}

    async def fake_load_evaluable(session, *, datasource_id, data_ids, limit):
        captured["limit"] = limit
        return 50, [SimpleNamespace(id=uuid.uuid4()) for _ in range(limit)]

    monkeypatch.setattr(evaluation_service.cleaned_repo, "load_evaluable", fake_load_evaluable)

    task = SimpleNamespace(
        datasource_id=uuid.uuid4(),
        params={"data_ids": [], "config": {"sample_limit": 20}},
    )
    rows, skipped = await evaluation_service._load_targets(AsyncMock(), task)
    assert captured["limit"] == 20
    assert len(rows) == 20
    assert skipped == 30
