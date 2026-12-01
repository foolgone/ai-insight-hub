"""管理员一键演示数据 Seed 与重置单测（P1）。"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.api.v1 import demo as demo_api
from app.services import demo_seed_service


def test_demo_datasource_id_is_deterministic_per_tenant() -> None:
    tenant_a = uuid.uuid4()
    tenant_b = uuid.uuid4()

    id_a1 = demo_seed_service.demo_datasource_id_for(tenant_a)
    id_a2 = demo_seed_service.demo_datasource_id_for(tenant_a)
    id_b = demo_seed_service.demo_datasource_id_for(tenant_b)

    assert id_a1 == id_a2
    assert id_a1 != id_b


def test_demo_routes_restricted_to_admin_roles() -> None:
    assert set(demo_api.ADMIN_ROLES) == {"platform_admin", "tenant_admin"}


async def test_seed_demo_data_idempotent_and_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    tenant_id = uuid.uuid4()
    user = SimpleNamespace(id=uuid.uuid4(), tenant_id=tenant_id, role="tenant_admin")
    session = AsyncMock()

    store: dict[str, dict[uuid.UUID, object]] = {
        "datasource": {},
        "raw": {},
        "cleaned": {},
        "analysis": {},
        "task": {},
        "knowledge": {},
        "report": {},
        "qa_dataset": {},
        "qa_version": {},
        "qa_item": {},
        "rag_run": {},
        "rag_result": {},
    }

    async def get_ds(_session, ds_id):
        return store["datasource"].get(ds_id)

    async def add_ds(_session, ds):
        store["datasource"][ds.id] = ds
        return ds

    async def del_ds(_session, ds):
        store["datasource"].pop(ds.id, None)
        for key in ("raw", "cleaned", "analysis", "task", "knowledge", "report"):
            store[key].clear()

    async def get_raw(_session, raw_id):
        return store["raw"].get(raw_id)

    async def add_raw(_session, raw):
        store["raw"][raw.id] = raw
        return raw

    async def get_cleaned(_session, dialogue_id):
        return store["cleaned"].get(dialogue_id)

    async def add_cleaned(_session, cleaned):
        cleaned.id = uuid.uuid4()
        store["cleaned"][cleaned.dialogue_id] = cleaned

    async def get_analysis(_session, analysis_id):
        return store["analysis"].get(analysis_id)

    async def add_analysis(_session, analysis):
        store["analysis"][analysis.id] = analysis

    async def get_task(_session, task_id):
        return store["task"].get(task_id)

    async def add_task(_session, task):
        store["task"][task.id] = task

    async def get_kb(_session, kb_id):
        return store["knowledge"].get(kb_id)

    async def add_kb(_session, kb):
        store["knowledge"][kb.id] = kb

    async def get_report(_session, report_id):
        return store["report"].get(report_id)

    async def add_report(_session, report):
        store["report"][report.id] = report

    async def get_qa_dataset(_session, dataset_id):
        return store["qa_dataset"].get(dataset_id)

    async def add_qa_dataset(_session, dataset):
        store["qa_dataset"][dataset.id] = dataset
        return dataset

    async def del_qa_dataset(_session, dataset):
        store["qa_dataset"].pop(dataset.id, None)
        store["qa_version"].clear()
        store["qa_item"].clear()

    async def get_qa_version(_session, version_id):
        return store["qa_version"].get(version_id)

    async def add_qa_version(_session, version):
        store["qa_version"][version.id] = version
        return version

    async def get_qa_item(_session, item_id):
        return store["qa_item"].get(item_id)

    async def add_qa_item(_session, item):
        store["qa_item"][item.id] = item
        return item

    async def get_rag_run(_session, run_id):
        return store["rag_run"].get(run_id)

    async def add_rag_run(_session, run):
        store["rag_run"][run.id] = run
        return run

    async def del_rag_run(_session, run):
        store["rag_run"].pop(run.id, None)
        store["rag_result"].clear()

    async def get_rag_result(_session, result_id):
        return store["rag_result"].get(result_id)

    async def add_rag_result(_session, result):
        store["rag_result"][result.id] = result

    async def update_stats(_session, ds, stats):
        ds.statistics = stats

    monkeypatch.setattr(demo_seed_service, "tenant_id_for_write", lambda _u: tenant_id)
    monkeypatch.setattr(demo_seed_service.repo, "get_datasource", get_ds)
    monkeypatch.setattr(demo_seed_service.repo, "add_datasource", add_ds)
    monkeypatch.setattr(demo_seed_service.repo, "delete_datasource", del_ds)
    monkeypatch.setattr(demo_seed_service.repo, "get_raw_data", get_raw)
    monkeypatch.setattr(demo_seed_service.repo, "add_raw_data", add_raw)
    monkeypatch.setattr(demo_seed_service.repo, "get_cleaned_by_dialogue", get_cleaned)
    monkeypatch.setattr(demo_seed_service.repo, "add_cleaned_data", add_cleaned)
    monkeypatch.setattr(demo_seed_service.repo, "get_analysis", get_analysis)
    monkeypatch.setattr(demo_seed_service.repo, "add_analysis", add_analysis)
    monkeypatch.setattr(demo_seed_service.repo, "get_task", get_task)
    monkeypatch.setattr(demo_seed_service.repo, "add_task", add_task)
    monkeypatch.setattr(demo_seed_service.repo, "get_knowledge", get_kb)
    monkeypatch.setattr(demo_seed_service.repo, "add_knowledge", add_kb)
    monkeypatch.setattr(demo_seed_service.repo, "get_report", get_report)
    monkeypatch.setattr(demo_seed_service.repo, "add_report", add_report)
    monkeypatch.setattr(demo_seed_service.repo, "get_qa_dataset", get_qa_dataset)
    monkeypatch.setattr(demo_seed_service.repo, "add_qa_dataset", add_qa_dataset)
    monkeypatch.setattr(demo_seed_service.repo, "delete_qa_dataset", del_qa_dataset)
    monkeypatch.setattr(demo_seed_service.repo, "get_qa_version", get_qa_version)
    monkeypatch.setattr(demo_seed_service.repo, "add_qa_version", add_qa_version)
    monkeypatch.setattr(demo_seed_service.repo, "get_qa_item", get_qa_item)
    monkeypatch.setattr(demo_seed_service.repo, "add_qa_item", add_qa_item)
    monkeypatch.setattr(demo_seed_service.repo, "get_rag_run", get_rag_run)
    monkeypatch.setattr(demo_seed_service.repo, "add_rag_run", add_rag_run)
    monkeypatch.setattr(demo_seed_service.repo, "delete_rag_run", del_rag_run)
    monkeypatch.setattr(demo_seed_service.repo, "get_rag_result", get_rag_result)
    monkeypatch.setattr(demo_seed_service.repo, "add_rag_result", add_rag_result)
    monkeypatch.setattr(demo_seed_service.repo, "update_datasource_statistics", update_stats)
    monkeypatch.setattr(
        demo_seed_service.storage_service,
        "save_bytes",
        MagicMock(return_value=SimpleNamespace(object_name="tenant/t/reports/r.md", size=128)),
    )

    first = await demo_seed_service.seed_demo_data(session, user=user, reset=False)
    assert first.dialogues == 3
    assert first.analyses == 3
    assert first.faqs == 4
    assert first.reports == 1
    assert len(store["datasource"]) == 1
    assert len(store["cleaned"]) == 3
    assert len(store["analysis"]) == 3
    assert len(store["task"]) == 5
    assert len(store["knowledge"]) == 4
    assert len(store["qa_dataset"]) == 1
    assert len(store["qa_version"]) == 2
    assert len(store["qa_item"]) == 4
    assert len(store["rag_run"]) == 2
    assert len(store["rag_result"]) == 18
    # 验证 5 维得分使用标准嵌套结构且含 suggestions
    for item in store["analysis"].values():
        dims = item.result["dimensions"]
        assert set(dims.keys()) == {
            "accuracy",
            "completeness",
            "hallucination",
            "tone",
            "compliance",
        }
        for dim_val in dims.values():
            assert isinstance(dim_val, dict) and "score" in dim_val
        assert isinstance(item.result["suggestions"], list) and len(item.result["suggestions"]) >= 1

    # 幂等再次调用不重复创建
    second = await demo_seed_service.seed_demo_data(session, user=user, reset=False)
    assert second.datasource_id == first.datasource_id
    assert len(store["cleaned"]) == 3
    assert len(store["knowledge"]) == 4

    # reset=True 先清后建
    rebuilt = await demo_seed_service.seed_demo_data(session, user=user, reset=True)
    assert rebuilt.reset is True
    assert len(store["datasource"]) == 1
    assert len(store["cleaned"]) == 3

    # 单独清空
    cleared = await demo_seed_service.reset_demo_data(session, user=user)
    assert cleared.deleted is True
    assert len(store["datasource"]) == 0

    # 再次清空返回 deleted=False
    cleared_again = await demo_seed_service.reset_demo_data(session, user=user)
    assert cleared_again.deleted is False
