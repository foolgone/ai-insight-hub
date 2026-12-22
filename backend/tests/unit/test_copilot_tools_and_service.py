"""Phase 5A 双模块只读工具集与 CopilotService 单元测试。"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import AIInsightHubException, PermissionDeniedError
from app.models.rag_evaluation import RagEvaluationResult, RagEvaluationRun
from app.repositories import copilot as copilot_repo
from app.schemas.copilot import CopilotActionConfirmIn, CopilotConfigIn, CopilotModuleConfig
from app.services.copilot import copilot_service
from app.services.copilot.action_executor import execute_action_card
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
                content="hi", sample_limit=None, max_steps=None, compare_run_id=None, mode=None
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


async def test_hitl_tool_exposure_and_blackbox_protection(monkeypatch) -> None:
    run = _make_run(execution_mode="query", with_retrieval=False)
    item_id = uuid.uuid4()
    run.item_selection = {"item_ids": [str(item_id)]}
    run.config_snapshot = {"thresholds": {"answer_correctness": 0.7}}
    qa_item = SimpleNamespace(
        id=item_id,
        version_id=run.dataset_version_id,
        item_key="Q-001",
        query="退货谁出运费？",
    )
    fake_results = [
        RagEvaluationResult(
            id=uuid.uuid4(),
            run_id=run.id,
            dataset_item_id=item_id,
            metric_name="answer_correctness",
            metric_version="v3",
            status="evaluated",
            score=0.2,
            details={},
        )
    ]

    from app.services.copilot import rag_eval_tools as tool_mod

    monkeypatch.setattr(tool_mod.eval_repo, "results_for_run", AsyncMock(return_value=fake_results))
    monkeypatch.setattr(tool_mod.eval_repo, "list_case_reviews", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        tool_mod.qa_repo, "get_items_by_ids", AsyncMock(return_value={item_id: qa_item})
    )
    monkeypatch.setattr(tool_mod.qa_repo, "list_versions", AsyncMock(return_value=[]))

    readonly_adapter = RagEvalToolAdapter(session=AsyncMock(), run=run, enable_hitl_actions=False)
    assert all(not s.name.startswith("propose_") for s in readonly_adapter.list_tools())
    blocked = await readonly_adapter.execute("propose_rerun_badcases", {})
    assert blocked.is_error is True

    hitl_adapter = RagEvalToolAdapter(session=AsyncMock(), run=run, enable_hitl_actions=True)
    names = {s.name for s in hitl_adapter.list_tools()}
    assert {
        "propose_rerun_badcases",
        "propose_add_qa_draft_items",
        "propose_record_knowledge_gap",
    } <= names

    rerun_res = await hitl_adapter.execute(
        "propose_rerun_badcases",
        {"top_k": 8, "retrieval_mode": "vector", "hybrid_alpha": 0.4, "reason": "黑盒试跑"},
    )
    assert rerun_res.is_error is False
    card = rerun_res.action_cards[0]
    assert card["action_type"] == "rerun_badcases"
    assert card["payload"]["top_k"] == 8
    # 黑盒模式应剔除不可见检索内部参数
    assert "retrieval_mode" not in card["payload"]
    assert "hybrid_alpha" not in card["payload"]
    assert card["preview"]["boundary_note"]

    draft_res = await hitl_adapter.execute(
        "propose_add_qa_draft_items",
        {"items": [{"query": "能开发票吗？", "expected_behavior": "abstain"}]},
    )
    assert draft_res.action_cards[0]["action_type"] == "add_qa_draft_items"
    assert draft_res.action_cards[0]["preview"]["will_create_draft"] is True


async def test_cleaning_hitl_proposals_guard_and_preview(monkeypatch) -> None:
    ds_id = uuid.uuid4()
    rec_id = uuid.uuid4()
    user_id = uuid.uuid4()
    row = SimpleNamespace(
        id=rec_id,
        datasource_id=ds_id,
        quality_score=88.0,
        review_status="pending",
        issues=[],
        user_message="怎么申请售后退款？",
        ai_response="在订单详情页点击申请售后。",
    )
    from app.services.copilot import cleaning_tools as c_mod

    monkeypatch.setattr(c_mod.cleaned_repo, "get_by_ids", AsyncMock(return_value={rec_id: row}))
    monkeypatch.setattr(
        c_mod.qa_repo,
        "list_datasets",
        AsyncMock(return_value=([SimpleNamespace(id=uuid.uuid4(), name="现有数据集")], None)),
    )

    readonly = CleaningToolAdapter(session=AsyncMock(), datasource_id=ds_id, datasource_name="售后日志")
    assert (await readonly.execute("propose_batch_review_cleaned_data", {})).is_error is True

    hitl = CleaningToolAdapter(
        session=AsyncMock(),
        datasource_id=ds_id,
        datasource_name="售后日志",
        enable_hitl_actions=True,
        user_id=user_id,
    )
    # 无筛选条件且无 record_ids 必须报错拒绝全表操作
    no_filter = await hitl.execute(
        "propose_batch_review_cleaned_data", {"review_status": "discarded"}
    )
    assert no_filter.is_error is True

    ok_batch = await hitl.execute(
        "propose_batch_review_cleaned_data",
        {"review_status": "approved", "record_ids": [str(rec_id)]},
    )
    assert ok_batch.is_error is False
    assert ok_batch.action_cards[0]["preview"]["matched_count"] == 1

    ok_extract = await hitl.execute("propose_extract_qa_draft_items", {"record_ids": [str(rec_id)]})
    assert ok_extract.is_error is False
    assert ok_extract.action_cards[0]["preview"]["available_datasets"][0]["name"] == "现有数据集"


async def test_action_executor_all_five_actions_and_service_confirm_cancel(monkeypatch) -> None:
    from app.services.copilot import action_executor as exec_mod

    user = SimpleNamespace(id=uuid.uuid4(), role="user")
    run_id = uuid.uuid4()
    ds_id = uuid.uuid4()
    audit_mock = AsyncMock()
    monkeypatch.setattr(exec_mod.audit_service, "record_high_risk", audit_mock)

    rag_scope: Any = SimpleNamespace(scope_type="rag_run", scope_id=run_id)
    ds_scope: Any = SimpleNamespace(scope_type="cleaning_datasource", scope_id=ds_id)
    user_arg: Any = user

    # 1) rerun_badcases
    fake_run = SimpleNamespace(id=uuid.uuid4(), status="pending", total_items=4)
    fake_task = SimpleNamespace(id=uuid.uuid4(), status="pending")
    monkeypatch.setattr(
        exec_mod.rag_evaluation_service,
        "rerun_badcases",
        AsyncMock(return_value=(fake_run, fake_task)),
    )
    out1 = await execute_action_card(
        AsyncMock(),
        user=user_arg,
        scope_session=rag_scope,
        card={
            "action_id": str(uuid.uuid4()),
            "action_type": "rerun_badcases",
            "title": "t",
            "summary": "s",
            "payload": {"scope": "both", "top_k": 5},
        },
        payload_override={"top_k": 10},
    )
    assert out1.dispatch_rag_eval == (fake_run, fake_task)
    assert out1.card["status"] == "executed"
    assert out1.card["payload"]["top_k"] == 10

    # 2) add_qa_draft_items (auto-create draft + insert)
    qa_ds = SimpleNamespace(id=uuid.uuid4(), user_id=user.id, name="售后考卷")
    draft_ver = SimpleNamespace(id=uuid.uuid4(), dataset_id=qa_ds.id, version=2, status="draft")
    monkeypatch.setattr(exec_mod.qa_repo, "get_dataset", AsyncMock(return_value=qa_ds))
    monkeypatch.setattr(exec_mod.qa_repo, "list_versions", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        exec_mod.qa_dataset_service, "create_version", AsyncMock(return_value=draft_ver)
    )
    monkeypatch.setattr(
        exec_mod.qa_repo, "insert_item_ignore_conflict", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(exec_mod.qa_repo, "count_items", AsyncMock(return_value=1))
    monkeypatch.setattr(exec_mod.qa_repo, "update_version_counts", AsyncMock())
    out2 = await execute_action_card(
        AsyncMock(),
        user=user_arg,
        scope_session=rag_scope,
        card={
            "action_id": str(uuid.uuid4()),
            "action_type": "add_qa_draft_items",
            "payload": {
                "dataset_id": str(qa_ds.id),
                "items": [{"query": "Q?", "expected_behavior": "abstain"}],
            },
        },
    )
    assert out2.card["result"]["inserted_count"] == 1
    assert out2.card["result"]["created_draft_version"] is True

    # 3) extract_qa_draft_items (create new dataset)
    monkeypatch.setattr(exec_mod.qa_repo, "get_dataset_by_name", AsyncMock(return_value=None))
    monkeypatch.setattr(
        exec_mod.qa_dataset_service, "create_dataset", AsyncMock(return_value=qa_ds)
    )
    monkeypatch.setattr(exec_mod.qa_repo, "list_versions", AsyncMock(return_value=[draft_ver]))
    out3 = await execute_action_card(
        AsyncMock(),
        user=user_arg,
        scope_session=ds_scope,
        card={
            "action_id": str(uuid.uuid4()),
            "action_type": "extract_qa_draft_items",
            "payload": {"new_dataset_name": "清洗提炼", "items": [{"query": "Q2?"}]},
        },
    )
    assert out3.card["result"]["inserted_count"] == 1
    assert out3.card["result"]["created_draft_version"] is False

    # 4) record_knowledge_gap
    gap_obj = SimpleNamespace(id=uuid.uuid4(), datasource_id=ds_id, question="缺口问题")
    monkeypatch.setattr(
        exec_mod.rag_evaluation_service,
        "promote_case_to_knowledge_gap",
        AsyncMock(return_value=(gap_obj, SimpleNamespace())),
    )
    out4 = await execute_action_card(
        AsyncMock(),
        user=user_arg,
        scope_session=rag_scope,
        card={
            "action_id": str(uuid.uuid4()),
            "action_type": "record_knowledge_gap",
            "payload": {"item_id": str(uuid.uuid4()), "priority": "high"},
        },
    )
    assert out4.card["result"]["gap_id"] == str(gap_obj.id)

    # 5) batch_review_cleaned_data
    monkeypatch.setattr(
        exec_mod.cleaning_service, "batch_review_cleaned_data", AsyncMock(return_value=3)
    )
    out5 = await execute_action_card(
        AsyncMock(),
        user=user_arg,
        scope_session=ds_scope,
        card={
            "action_id": str(uuid.uuid4()),
            "action_type": "batch_review_cleaned_data",
            "payload": {"review_status": "approved", "record_ids": [str(uuid.uuid4())]},
        },
    )
    assert out5.card["result"]["updated_count"] == 3
    assert audit_mock.await_count == 5

    # confirm_action / cancel_action 404 & 409 & success
    monkeypatch.setattr(copilot_repo, "find_message_by_action_id", AsyncMock(return_value=None))
    with pytest.raises(AIInsightHubException) as exc_404:
        await copilot_service.cancel_action(AsyncMock(), user_arg, action_id="missing")
    assert exc_404.value.status_code == 404

    sess_obj = SimpleNamespace(scope_type="cleaning_datasource", scope_id=ds_id)
    msg_obj = SimpleNamespace(
        action_cards=[
            {"action_id": "a1", "action_type": "batch_review_cleaned_data", "status": "executed"}
        ]
    )
    monkeypatch.setattr(
        copilot_repo, "find_message_by_action_id", AsyncMock(return_value=(sess_obj, msg_obj, 0))
    )
    monkeypatch.setattr(copilot_service, "_resolve_scope", AsyncMock(return_value=({}, "p", "t")))
    monkeypatch.setattr(copilot_repo, "get_config", AsyncMock(return_value=None))
    with pytest.raises(AIInsightHubException) as exc_409:
        await copilot_service.confirm_action(
            AsyncMock(),
            user,  # type: ignore[arg-type]
            action_id="a1",
            payload=CopilotActionConfirmIn(),
        )
    assert exc_409.value.status_code == 409

    # pending cancel
    msg_pending = SimpleNamespace(
        action_cards=[
            {"action_id": "a2", "action_type": "batch_review_cleaned_data", "status": "pending"}
        ]
    )
    monkeypatch.setattr(
        copilot_repo,
        "find_message_by_action_id",
        AsyncMock(return_value=(sess_obj, msg_pending, 0)),
    )
    update_cards_mock = AsyncMock()
    monkeypatch.setattr(copilot_repo, "update_message_action_cards", update_cards_mock)
    cancelled = await copilot_service.cancel_action(
        AsyncMock(), user, action_id="a2"  # type: ignore[arg-type]
    )
    assert cancelled["status"] == "cancelled"
    assert update_cards_mock.await_count == 1


def test_all_api_routes_enforce_snake_case_response_model_by_alias() -> None:
    """回归防线：所有带 response_model 的 FastAPI 路由必须显式设置 response_model_by_alias=False。"""
    from fastapi.routing import APIRoute

    from app.main import app

    violations = [
        f"{sorted(route.methods or [])} {route.path}"
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.response_model is not None
        and route.response_model_by_alias
    ]
    assert violations == [], f"以下路由缺失 response_model_by_alias=False: {violations}"


async def test_rag_eval_playground_probe_variants_budget_and_blackbox(monkeypatch) -> None:
    from contextlib import asynccontextmanager

    from app.services.copilot import playground_probe as probe_mod

    ds_id = uuid.uuid4()
    item_id = uuid.uuid4()
    user_arg: Any = SimpleNamespace(id=uuid.uuid4(), role="user")

    # 1) byo_traces 与 allow_playground_probe=False 均不暴露 run_playground_probe
    byo_run = _make_run(execution_mode="query", with_retrieval=False)
    byo_run.adapter = "byo_traces"
    byo_adapter = RagEvalToolAdapter(
        session=AsyncMock(), run=byo_run, user=user_arg, allow_playground_probe=True
    )
    assert "run_playground_probe" not in {s.name for s in byo_adapter.list_tools()}

    kb_run = _make_run(execution_mode="query", with_retrieval=True)
    kb_run.adapter = "knowledge_base"
    kb_run.retrieval_config = {"datasource_id": str(ds_id), "top_k": 5}
    disabled_adapter = RagEvalToolAdapter(
        session=AsyncMock(), run=kb_run, user=user_arg, allow_playground_probe=False
    )
    assert "run_playground_probe" not in {s.name for s in disabled_adapter.list_tools()}
    disabled_res = await disabled_adapter.execute(
        "run_playground_probe", {"item_id_or_key": "Q-001", "variants": [{"label": "A"}]}
    )
    assert disabled_res.is_error is True

    # 2) 灰盒 knowledge_base 试跑 2 组参数（其中 1 组异常，1 组胜出），验证 Nested Savepoint + 预算消耗
    qa_item = SimpleNamespace(
        id=item_id,
        version_id=kb_run.dataset_version_id,
        item_key="Q-001",
        query="七天无理由退货谁出运费？",
    )
    parent_results = [
        RagEvaluationResult(
            id=uuid.uuid4(),
            run_id=kb_run.id,
            dataset_item_id=item_id,
            metric_name="answer_correctness",
            metric_version="v3",
            status="evaluated",
            score=0.4,
            details={},
        )
    ]

    class _FakeSession:
        def __init__(self) -> None:
            self.nested_entered = 0

        @asynccontextmanager
        async def begin_nested(self):  # noqa: ANN202
            self.nested_entered += 1
            yield self

    fake_session = _FakeSession()
    monkeypatch.setattr(probe_mod.qa_repo, "get_item_by_key", AsyncMock(return_value=qa_item))
    monkeypatch.setattr(
        probe_mod.eval_repo, "results_for_item", AsyncMock(return_value=parent_results)
    )
    monkeypatch.setattr(
        probe_mod.eval_repo, "results_for_run", AsyncMock(return_value=parent_results)
    )
    monkeypatch.setattr(probe_mod.trace_repo, "get_trace", AsyncMock(return_value=None))

    call_idx = 0

    async def _fake_run_playground(session, *, user, payload):  # noqa: ANN001, ANN202
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return SimpleNamespace(
                trace_id=uuid.uuid4(),
                execution_status="success",
                error_message=None,
                answer="新版回答：质量问题卖家承担，七天无理由买家承担。",
                retrieved_contexts=[{"content": "c1"}],
                metrics={
                    "answer_correctness": SimpleNamespace(status="evaluated", score=0.9),
                    "faithfulness": SimpleNamespace(status="evaluated", score=0.95),
                },
                symptom_tag=None,
                auto_root_cause=None,
                total_latency_ms=320,
                latency_ms=280,
            )
        raise RuntimeError("模拟单组失败")

    monkeypatch.setattr(probe_mod.rag_playground_service, "run_playground", _fake_run_playground)

    enabled_adapter = RagEvalToolAdapter(
        session=fake_session,  # type: ignore[arg-type]
        run=kb_run,
        user=user_arg,
        allow_playground_probe=True,
    )
    assert "run_playground_probe" in {s.name for s in enabled_adapter.list_tools()}

    res = await enabled_adapter.execute(
        "run_playground_probe",
        {
            "item_id_or_key": "Q-001",
            "variants": [
                {"label": "方案A：top_k=10", "top_k": 10},
                {"label": "方案B：失败组", "top_k": 20},
            ],
        },
    )
    assert res.is_error is False
    assert res.probe_report is not None
    assert fake_session.nested_entered == 2
    assert res.probe_report["winner_label"] == "方案A：top_k=10"
    assert res.probe_report["variants"][0]["deltas"]["answer_correctness"] == pytest.approx(0.5)
    assert res.probe_report["variants"][1]["status"] == "error"
    assert res.probe_report["probes_used"] == 2

    # 第 2 次调用只剩 1 组预算，第 3 次预算耗尽报错
    monkeypatch.setattr(
        probe_mod.rag_playground_service,
        "run_playground",
        AsyncMock(
            return_value=SimpleNamespace(
                trace_id=uuid.uuid4(),
                execution_status="success",
                error_message=None,
                answer="ok",
                retrieved_contexts=[],
                metrics={"answer_correctness": SimpleNamespace(status="evaluated", score=0.7)},
                symptom_tag=None,
                auto_root_cause=None,
                total_latency_ms=100,
                latency_ms=90,
            )
        ),
    )
    res2 = await enabled_adapter.execute(
        "run_playground_probe",
        {
            "item_id_or_key": "Q-001",
            "variants": [{"label": "C1"}, {"label": "C2"}],
        },
    )
    assert res2.probe_report is not None
    assert len(res2.probe_report["variants"]) == 1
    assert res2.probe_report["probes_used"] == 3

    res3 = await enabled_adapter.execute(
        "run_playground_probe",
        {"item_id_or_key": "Q-001", "variants": [{"label": "D"}]},
    )
    assert res3.is_error is True

    # 3) 黑盒 http_target 自动忽略内部检索参数并写入 boundary_note
    bb_run = _make_run(execution_mode="query", with_retrieval=False)
    bb_run.dataset_version_id = kb_run.dataset_version_id
    bb_run.adapter = "http_target"
    bb_run.retrieval_config = {"target_id": str(uuid.uuid4())}
    bb_adapter = RagEvalToolAdapter(
        session=fake_session,  # type: ignore[arg-type]
        run=bb_run,
        user=user_arg,
        allow_playground_probe=True,
    )
    bb_res = await bb_adapter.execute(
        "run_playground_probe",
        {
            "item_id_or_key": "Q-001",
            "variants": [{"label": "黑盒试跑", "top_k": 8, "retrieval_mode": "vector"}],
        },
    )
    assert bb_res.is_error is False
    assert bb_res.probe_report is not None
    assert bb_res.probe_report["epistemic_boundary"] == "blackbox_only"
    assert bb_res.probe_report["boundary_note"]
    assert "retrieval_mode" not in bb_res.probe_report["variants"][0]["params"]

    # 4) merge_config 保留 allow_playground_probe
    merged = merge_config(
        {"rag_evaluation": {"allow_playground_probe": False}}, sample_limit=20, max_steps=6
    )
    assert merged.rag_evaluation.allow_playground_probe is False
    assert merged.cleaning.allow_playground_probe is False


async def test_rag_eval_playground_probe_knowledge_base_without_datasource_id(
    monkeypatch,
) -> None:
    """knowledge_base Run 缺少 datasource_id 快照时应允许交由适配器回落默认数据源。"""
    from contextlib import asynccontextmanager

    from app.services.copilot import playground_probe as probe_mod

    kb_run = _make_run(execution_mode="query", with_retrieval=False)
    kb_run.adapter = "knowledge_base"
    kb_run.retrieval_config = {"split": "test", "top_k": 5, "precision_mode": "at_k"}
    kb_run.config_snapshot = {}

    item_id = uuid.uuid4()
    qa_item = SimpleNamespace(
        id=item_id,
        version_id=kb_run.dataset_version_id,
        item_key="Q-NODS",
        query="测试默认数据源回落？",
    )

    class _FakeSession:
        @asynccontextmanager
        async def begin_nested(self):  # noqa: ANN202
            yield self

    captured_payloads: list[Any] = []

    async def _fake_run_playground(session, *, user, payload):  # noqa: ANN001, ANN202
        captured_payloads.append(payload)
        return SimpleNamespace(
            trace_id=uuid.uuid4(),
            execution_status="success",
            error_message=None,
            answer="回落默认知识库成功回答",
            retrieved_contexts=[{"content": "默认片段"}],
            metrics={"answer_correctness": SimpleNamespace(status="evaluated", score=0.88)},
            symptom_tag=None,
            auto_root_cause=None,
            total_latency_ms=150,
            latency_ms=120,
        )

    monkeypatch.setattr(probe_mod.qa_repo, "get_item_by_key", AsyncMock(return_value=qa_item))
    monkeypatch.setattr(probe_mod.eval_repo, "results_for_item", AsyncMock(return_value=[]))
    monkeypatch.setattr(probe_mod.eval_repo, "results_for_run", AsyncMock(return_value=[]))
    monkeypatch.setattr(probe_mod.trace_repo, "get_trace", AsyncMock(return_value=None))
    monkeypatch.setattr(probe_mod.rag_playground_service, "run_playground", _fake_run_playground)

    adapter = RagEvalToolAdapter(
        session=_FakeSession(),  # type: ignore[arg-type]
        run=kb_run,
        user=SimpleNamespace(id=uuid.uuid4(), role="user"),  # type: ignore[arg-type]
        allow_playground_probe=True,
    )
    res = await adapter.execute(
        "run_playground_probe",
        {
            "item_id_or_key": "Q-NODS",
            "variants": [{"label": "默认回落组", "top_k": 10}],
        },
    )
    assert res.is_error is False
    assert res.probe_report is not None
    assert len(captured_payloads) == 1
    assert captured_payloads[0].adapter == "knowledge_base"
    assert captured_payloads[0].datasource_id is None
    assert res.probe_report["winner_label"] == "默认回落组"


async def test_cleaning_export_tool_readonly_and_empty_match(monkeypatch) -> None:
    from app.services.copilot import cleaning_tools

    ds_id = uuid.uuid4()
    preview_row = SimpleNamespace(
        id=uuid.uuid4(),
        quality_score=90.0,
        review_status="approved",
        issues=[],
        user_message="退款怎么申请？",
        ai_response="在订单详情点击申请退款。",
        review_note="优质样例",
        timestamp=None,
        original_user_message=None,
        original_ai_response=None,
    )

    adapter = CleaningToolAdapter(
        session=AsyncMock(),
        datasource_id=ds_id,
        datasource_name="售后库",
        sample_limit=20,
        enable_hitl_actions=False,
    )
    assert "export_cleaned_data" in {s.name for s in adapter.list_tools()}

    monkeypatch.setattr(
        cleaning_tools.cleaned_repo,
        "list_for_export",
        AsyncMock(return_value=([preview_row], 15)),
    )
    res = await adapter.execute(
        "export_cleaned_data",
        {"format": "md", "triage_zone": "green", "review_status": "approved", "limit": 10},
    )
    assert res.is_error is False
    assert res.export_artifact is not None
    assert res.export_artifact["format"] == "md"
    assert res.export_artifact["matched_count"] == 15
    assert res.export_artifact["export_count"] == 10
    assert res.export_artifact["truncated"] is True
    assert "退款怎么申请？" in res.export_artifact["preview_md"]
    assert len(res.export_artifact["available_formats"]) == 4

    # 非法格式报错
    bad = await adapter.execute("export_cleaned_data", {"format": "docx"})
    assert bad.is_error is True

    # 0 条命中时不生成下载卡片
    monkeypatch.setattr(
        cleaning_tools.cleaned_repo,
        "list_for_export",
        AsyncMock(return_value=([], 0)),
    )
    empty = await adapter.execute("export_cleaned_data", {"format": "csv", "keyword": "不存在"})
    assert empty.is_error is False
    assert empty.export_artifact is None
    assert "0 条" in empty.summary


async def test_cleaning_sample_records_forwards_triage_and_has_issues(monkeypatch) -> None:
    from app.services.copilot import cleaning_tools

    captured_kwargs: dict[str, Any] = {}

    async def _fake_list(session, ds_id, **kwargs):  # noqa: ANN001, ANN202
        captured_kwargs.update(kwargs)
        return [], SimpleNamespace(total=0)

    monkeypatch.setattr(cleaning_tools.cleaned_repo, "list_for_datasource", _fake_list)
    adapter = CleaningToolAdapter(
        session=AsyncMock(),
        datasource_id=uuid.uuid4(),
        datasource_name="测试数据源",
        sample_limit=25,
    )
    res = await adapter.execute(
        "sample_cleaned_records",
        {"triage_zone": "red", "has_issues": True},
    )
    assert res.is_error is False
    assert captured_kwargs["triage_zone"] == "red"
    assert captured_kwargs["has_issues"] is True
    assert captured_kwargs["params"].limit == 20


async def test_cleaning_export_tool_supports_templates_fields_and_custom(monkeypatch) -> None:
    from app.services.copilot import cleaning_tools

    preview_row = SimpleNamespace(
        id=uuid.UUID("11111111-2222-3333-4444-555555555555"),
        quality_score=91.0,
        review_status="approved",
        issues=[],
        user_message="如何开发票？",
        ai_response="订单完成后在开票中心提交抬头即可。",
        review_note=None,
        timestamp=None,
        original_user_message=None,
        original_ai_response=None,
    )
    monkeypatch.setattr(
        cleaning_tools.cleaned_repo,
        "list_for_export",
        AsyncMock(return_value=([preview_row], 1)),
    )
    adapter = CleaningToolAdapter(
        session=AsyncMock(),
        datasource_id=uuid.uuid4(),
        datasource_name="财税库",
        sample_limit=20,
    )

    # 1) rag_kb 纯净知识库版
    kb_res = await adapter.execute("export_cleaned_data", {"format": "md", "template": "rag_kb"})
    assert kb_res.is_error is False
    assert kb_res.export_artifact is not None
    assert kb_res.export_artifact["template"] == "rag_kb"
    assert "## 如何开发票？" in kb_res.export_artifact["preview_md"]
    assert "质量分：" not in kb_res.export_artifact["preview_md"]

    # 2) custom_template 自动切 custom 模式并渲染预览
    custom_res = await adapter.execute(
        "export_cleaned_data",
        {
            "format": "md",
            "custom_template": "Q{index}: {user_message} => {ai_response}",
            "fields": ["user_message", "ai_response"],
        },
    )
    assert custom_res.is_error is False
    assert custom_res.export_artifact is not None
    assert custom_res.export_artifact["template"] == "custom"
    assert custom_res.export_artifact["fields"] == ["user_message", "ai_response"]
    assert "Q1: 如何开发票？ => 订单完成后在开票中心提交抬头即可。" in custom_res.export_artifact["preview_md"]

    # 3) 非法字段报错
    bad_field = await adapter.execute(
        "export_cleaned_data", {"format": "csv", "fields": ["bad_col"]}
    )
    assert bad_field.is_error is True

    # 4) template=custom 但缺 custom_template 报错
    missing_tpl = await adapter.execute(
        "export_cleaned_data", {"format": "md", "template": "custom"}
    )
    assert missing_tpl.is_error is True
