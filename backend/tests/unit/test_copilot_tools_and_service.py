"""Phase 5A 双模块只读工具集与 CopilotService 单元测试。"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import PermissionDeniedError
from app.models.rag_evaluation import RagEvaluationResult, RagEvaluationRun
from app.repositories import copilot as copilot_repo
from app.schemas.copilot import CopilotConfigIn, CopilotModuleConfig
from app.services.copilot import copilot_service
from app.services.copilot.cleaning_tools import CleaningToolAdapter
from app.services.copilot.defaults import merge_config
from app.services.copilot.rag_eval_tools import RagEvalToolAdapter, _detect_epistemic_boundary

pytestmark = pytest.mark.unit


def _make_run(*, execution_mode: str = "query", with_retrieval: bool = False) -> RagEvaluationRun:
    metrics = {
        "answer_correctness": {"mean": 0.62, "evaluated": 10},
        "answer_relevancy": {"mean": 0.78, "evaluated": 10},
    }
    if with_retrieval:
        metrics["context_recall"] = {"mean": 0.55, "evaluated": 10}
        metrics["faithfulness"] = {"mean": 0.72, "evaluated": 10}
    return RagEvaluationRun(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        dataset_id=uuid.uuid4(),
        dataset_name="客服售后考卷",
        dataset_version_id=uuid.uuid4(),
        execution_mode=execution_mode,
        adapter="external_http",
        status="completed",
        total_items=10,
        evaluated_items=10,
        failed_items=0,
        invalid_items=0,
        skipped_items=0,
        aggregate={"metrics": metrics},
    )


def test_detect_epistemic_boundary_blackbox_vs_graybox() -> None:
    bb_run = _make_run(execution_mode="query", with_retrieval=False)
    boundary, forbidden = _detect_epistemic_boundary(bb_run)
    assert boundary == "blackbox_only"
    assert len(forbidden) >= 2

    gb_run = _make_run(execution_mode="query", with_retrieval=True)
    gb_boundary, gb_forbidden = _detect_epistemic_boundary(gb_run)
    assert gb_boundary == "graybox_full"
    assert gb_forbidden == []


async def test_rag_eval_tools_list_badcases_and_summary(monkeypatch) -> None:
    run = _make_run(execution_mode="query", with_retrieval=False)
    item_id = uuid.uuid4()
    fake_results = [
        RagEvaluationResult(
            id=uuid.uuid4(),
            run_id=run.id,
            dataset_item_id=item_id,
            metric_name="answer_correctness",
            metric_version="v3",
            status="evaluated",
            score=0.2,
            details={"reason": "遗漏运费退还条件"},
        )
    ]
    qa_item = SimpleNamespace(
        id=item_id,
        version_id=run.dataset_version_id,
        item_key="Q-007",
        query="七天无理由退货谁出运费？",
        category="after_sales",
        item_metadata={"expected_behavior": "answer"},
    )

    from app.services.copilot import rag_eval_tools as tool_mod

    monkeypatch.setattr(tool_mod.eval_repo, "results_for_run", AsyncMock(return_value=fake_results))
    monkeypatch.setattr(tool_mod.eval_repo, "list_case_reviews", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        tool_mod.qa_repo, "get_items_by_ids", AsyncMock(return_value={item_id: qa_item})
    )

    adapter = RagEvalToolAdapter(session=AsyncMock(), run=run, sample_limit=10)
    summary_res = await adapter.execute("get_run_summary", {})
    assert summary_res.data["epistemic_boundary"] == "blackbox_only"
    assert summary_res.data["forbidden_claims"]

    bad_res = await adapter.execute("list_badcases", {"max_score": 0.5})
    assert bad_res.data["total_matched"] == 1
    assert bad_res.data["items"][0]["item_key"] == "Q-007"
    assert bad_res.citations[0]["kind"] == "rag_case"
    assert bad_res.citations[0]["id"] == str(item_id)


async def test_cleaning_tools_overview_and_sample(monkeypatch) -> None:
    ds_id = uuid.uuid4()
    rec_id = uuid.uuid4()
    fake_row = SimpleNamespace(
        id=rec_id,
        datasource_id=ds_id,
        quality_score=45.0,
        review_status="pending",
        issues=["empty_ai_response"],
        user_message="怎么开发票？",
        ai_response="",
    )

    from app.services.copilot import cleaning_tools as c_mod

    monkeypatch.setattr(
        c_mod.cleaned_repo, "stats_for_datasource", AsyncMock(return_value=(30, 72.5))
    )
    monkeypatch.setattr(
        c_mod.cleaned_repo,
        "review_summary_for_datasource",
        AsyncMock(return_value={"total": 30, "pending": 12, "approved": 18, "discarded": 0}),
    )
    monkeypatch.setattr(
        c_mod.cleaned_repo,
        "score_buckets_for_datasource",
        AsyncMock(return_value={"lt_60": 5, "mid_60_79": 10, "gte_80": 15, "unscored": 0}),
    )
    monkeypatch.setattr(
        c_mod.cleaned_repo,
        "list_for_datasource",
        AsyncMock(return_value=([fake_row], SimpleNamespace(total=1))),
    )

    adapter = CleaningToolAdapter(session=AsyncMock(), datasource_id=ds_id, datasource_name="售后日志")
    ov = await adapter.execute("get_cleaning_overview", {})
    assert ov.data["active_total"] == 30
    assert ov.data["score_buckets"]["lt_60"] == 5

    samples = await adapter.execute("sample_cleaned_records", {"max_score": 60})
    assert samples.data["total_matched"] == 1
    assert samples.citations[0]["kind"] == "cleaned_record"
    assert samples.citations[0]["id"] == str(rec_id)


def test_merge_config_preserves_defaults_and_overrides() -> None:
    cfg = merge_config(
        {"cleaning": {"enabled": False, "custom_instructions": "重点看重复"}},
        sample_limit=30,
        max_steps=8,
    )
    assert cfg.cleaning.enabled is False
    assert cfg.cleaning.custom_instructions == "重点看重复"
    assert len(cfg.cleaning.quick_prompts) >= 3
    assert cfg.rag_evaluation.enabled is True
    assert cfg.sample_limit == 30
    assert cfg.max_steps == 8


async def test_copilot_service_rejects_disabled_module(monkeypatch) -> None:
    user = SimpleNamespace(id=uuid.uuid4(), role="user")
    cfg_out = merge_config({"cleaning": {"enabled": False}}, sample_limit=20, max_steps=6)
    monkeypatch.setattr(copilot_service, "get_config", AsyncMock(return_value=cfg_out))

    with pytest.raises(PermissionDeniedError):
        await copilot_service.prepare_stream(
            AsyncMock(),
            user,  # type: ignore[arg-type]
            scope_type="cleaning_datasource",
            scope_id=uuid.uuid4(),
            payload=SimpleNamespace(  # type: ignore[arg-type]
                content="hi", sample_limit=None, max_steps=None, compare_run_id=None
            ),
        )


async def test_copilot_service_update_config(monkeypatch) -> None:
    user = SimpleNamespace(id=uuid.uuid4(), role="user")
    monkeypatch.setattr(copilot_repo, "get_config", AsyncMock(return_value=None))
    upsert_mock = AsyncMock(
        return_value=SimpleNamespace(
            modules={
                "cleaning": {
                    "enabled": False,
                    "mode": "readonly",
                    "custom_instructions": "test",
                    "quick_prompts": ["q1"],
                }
            },
            sample_limit=25,
            max_steps=5,
        )
    )
    monkeypatch.setattr(copilot_repo, "upsert_config", upsert_mock)

    out = await copilot_service.update_config(
        AsyncMock(),
        user,  # type: ignore[arg-type]
        CopilotConfigIn(
            cleaning=CopilotModuleConfig(
                enabled=False, custom_instructions="test", quick_prompts=["q1"]
            ),
            sample_limit=25,
            max_steps=5,
        ),
    )
    assert out.cleaning.enabled is False
    assert out.sample_limit == 25
    assert out.max_steps == 5
