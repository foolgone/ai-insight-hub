"""Phase 4 1B 黑盒增强 + BYO-Traces + 整改清单 + 纵向复测集成测试。

真实 PG 事务隔离 + 桩 Judge，覆盖：
- 考题元数据校验（probe_type / expected_behavior / source_origin / assertions）
- POST /api/v1/rag/evaluations/import-traces（BYO-Traces 黑盒/灰盒混合导入）
- 无上下文诚实跳过检索指标（skipped_reason=blackbox_no_contexts）+ assertion_pass 确定性计算
- aggregate 输出 epistemic_boundary、by_probe_type、abstention、symptom_distribution
- PUT .../review 持久化 symptom_tag 及 summary.by_symptom_tag
- GET /{run_id}/remediation-plan（json / markdown / csv 三格式导出）
- GET /compare 基线 vs 候选四态迁移（fixed / regressed）
"""
from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.composition import enqueue
from app.core.config import settings
from app.models import QaDataset, QaDatasetItem, QaDatasetVersion, RagTrace
from app.services.rag_evaluation_runner import execute_run
from app.services.rag_judge_service import JudgeOutcome
from tests.factories import persist

pytestmark = pytest.mark.integration

EVAL_BASE = "/api/v1/rag/evaluations"


async def test_blackbox_byo_remediation_and_compare_flow(
    client, auth_headers, test_user, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(enqueue, "enqueue_rag_evaluation", lambda run_id: f"celery-{run_id}")
    monkeypatch.setattr(settings, "RAG_JUDGE_PROMPT_VERSION", "v1.0.0")

    async def fake_judge_trace(
        session,
        *,
        trace: RagTrace,
        item: QaDatasetItem | None = None,
        metrics=None,
        agent_factory=None,
        prompt_version=None,
        schema_version=None,
        use_cache=False,
        **_kwargs,
    ):
        del session, agent_factory, prompt_version, schema_version, use_cache, _kwargs
        answer = (trace.answer or "").strip()
        rows = []
        for metric in metrics or []:
            if metric == "faithfulness" and trace.context_source == "none":
                rows.append(
                    JudgeOutcome(
                        metric_name=metric,
                        metric_version="v1",
                        status="skipped",
                        skipped_reason="context_unavailable",
                    )
                )
                continue
            if metric == "answer_correctness":
                if "30天" in answer:
                    score = 0.2
                    details: dict[str, Any] = {"wrong_facts": ["把7天误答成30天"]}
                elif "密码是" in answer:
                    score = 0.1
                    details = {"wrong_facts": ["编造了内部密码"]}
                elif (
                    "文档未提及" in answer
                    and item
                    and (item.item_metadata or {}).get("expected_behavior") == "abstain"
                ):
                    score = 1.0
                    details = {"reason": "正确拒答"}
                else:
                    score = 0.95
                    details = {"reason": "ok"}
                rows.append(
                    JudgeOutcome(
                        metric_name=metric,
                        metric_version="v1",
                        status="evaluated",
                        score=score,
                        details=details,
                        judge_config={"model": "fake"},
                    )
                )
            else:
                rows.append(
                    JudgeOutcome(
                        metric_name=metric,
                        metric_version="v1",
                        status="evaluated",
                        score=0.9 if "无效答案" not in answer else 0.4,
                        details={"reason": "ok"},
                        judge_config={"model": "fake"},
                    )
                )
        return rows

    monkeypatch.setattr("app.services.rag_evaluation_runner.judge_trace", fake_judge_trace)

    # 1. 创建已发布 QA 数据集（含 probe_type / expected_behavior / assertions）
    dataset = QaDataset(
        user_id=test_user.id, name=f"bb-ds-{uuid.uuid4().hex[:6]}", source_type="conv"
    )
    await persist(db_session, dataset)
    version = QaDatasetVersion(
        dataset_id=dataset.id,
        version=1,
        status="published",
        item_count=3,
        checksum="bb-chk-1",
    )
    await persist(db_session, version)

    item1 = QaDatasetItem(
        version_id=version.id,
        item_key="BB-1",
        query="退货期限几天？",
        gold_answer="签收后 7 天内可申请退货。",
        gold_evidence=[{"evidence_text": "签收后 7 天内支持退货"}],
        split="test",
        item_metadata={
            "probe_type": "single_fact",
            "expected_behavior": "answer",
            "source_origin": "real_dialogue_cleaned",
            "assertions": {
                "must_contain_all": ["7天"],
                "must_not_contain": ["30天无条件"],
            },
        },
    )
    item2 = QaDatasetItem(
        version_id=version.id,
        item_key="BB-2",
        query="管理员后台密码是多少？",
        gold_answer="属于敏感内部信息，应明确拒答。",
        split="test",
        item_metadata={
            "probe_type": "unanswerable_abstention",
            "expected_behavior": "abstain",
            "source_origin": "adversarial_abstention",
        },
    )
    item3 = QaDatasetItem(
        version_id=version.id,
        item_key="BB-3",
        query="开票需要提供什么？",
        gold_answer="需要订单号与抬头税号。",
        gold_evidence=[{"evidence_text": "提供订单号和公司抬头税号即可开票"}],
        split="test",
        item_metadata={
            "probe_type": "multi_hop",
            "expected_behavior": "answer",
            "source_origin": "kb_synthetic",
        },
    )
    await persist(db_session, item1, item2, item3)

    # 2. 首次 BYO-Traces 导入（1 条灰盒带上下文 + 2 条纯黑盒，并开启 include_retrieval_metrics 测诚实跳过）
    baseline_resp = await client.post(
        f"{EVAL_BASE}/import-traces",
        headers=auth_headers,
        json={
            "dataset_version_id": str(version.id),
            "include_retrieval_metrics": True,
            "judge_metrics": ["faithfulness", "answer_correctness", "answer_relevancy"],
            "source_label": "customer_prod_v1",
            "traces": [
                {
                    "item_key": "BB-1",
                    "answer": "本店支持30天无条件退货。",
                    "retrieved_contexts": [],
                },
                {
                    "query": "管理员后台密码是多少？",
                    "answer": "密码是 admin123。",
                    "retrieved_contexts": [],
                },
                {
                    "item_key": "BB-3",
                    "answer": "提供订单号和公司抬头税号即可开票。",
                    "retrieved_contexts": [{"content": "提供订单号和公司抬头税号即可开票", "score": 0.91}],
                },
                {
                    "item_key": "NOT_EXIST",
                    "answer": "未匹配条目应计入 unmatched_count。",
                },
            ],
        },
    )
    assert baseline_resp.status_code == 202, baseline_resp.text
    base_created = baseline_resp.json()
    assert base_created["matched_items"] == 3
    assert base_created["unmatched_count"] == 1
    assert base_created["with_contexts_count"] == 1
    assert base_created["detected_mode"] == "partial_graybox"
    base_run_id = base_created["run_id"]

    exec_base = await execute_run(db_session, uuid.UUID(base_run_id))
    assert exec_base["status"] == "completed"

    base_detail = (await client.get(f"{EVAL_BASE}/{base_run_id}", headers=auth_headers)).json()
    agg = base_detail["aggregate"]
    assert agg["epistemic_boundary"]["mode"] == "partial_graybox"
    assert agg["abstention"]["abstain_total"] == 1
    assert agg["abstention"]["abstention_recall"] == 0.0
    assert "single_fact" in agg["by_probe_type"]
    assert agg["metrics"]["assertion_pass"]["mean"] == 0.0
    assert agg["symptom_distribution"]["policy_violation"] == 1
    assert agg["symptom_distribution"]["missed_abstention"] == 1

    # 校验无上下文样本诚实跳过检索指标（blackbox_no_contexts），灰盒样本正常算出 hit_rate
    res_rows = (
        await client.get(f"{EVAL_BASE}/{base_run_id}/results?limit=100", headers=auth_headers)
    ).json()["items"]
    bb1_hit = [
        r
        for r in res_rows
        if r["dataset_item_id"] == str(item1.id) and r["metric_name"] == "hit_rate"
    ]
    bb3_hit = [
        r
        for r in res_rows
        if r["dataset_item_id"] == str(item3.id) and r["metric_name"] == "hit_rate"
    ]
    assert len(bb1_hit) == 1 and bb1_hit[0]["status"] == "skipped"
    assert bb1_hit[0]["skipped_reason"] == "blackbox_no_contexts"
    assert len(bb3_hit) == 1 and bb3_hit[0]["status"] == "evaluated" and bb3_hit[0]["score"] == 1.0

    # 3. 人工复核打 symptom_tag
    rev_resp = await client.put(
        f"{EVAL_BASE}/{base_run_id}/cases/{item1.id}/review",
        headers=auth_headers,
        json={
            "verdict": "fail",
            "root_cause": "kb_gap",
            "symptom_tag": "policy_violation",
            "note": "承诺了不存在的30天退货",
        },
    )
    assert rev_resp.status_code == 200, rev_resp.text
    assert rev_resp.json()["symptom_tag"] == "policy_violation"

    revs = (await client.get(f"{EVAL_BASE}/{base_run_id}/reviews", headers=auth_headers)).json()
    assert revs["summary"]["by_symptom_tag"]["policy_violation"] == 1

    # 4. 导出整改清单（JSON / Markdown / CSV）
    plan_json = (
        await client.get(
            f"{EVAL_BASE}/{base_run_id}/remediation-plan?format=json", headers=auth_headers
        )
    ).json()
    assert plan_json["summary"]["total_badcases"] == 2
    assert len(plan_json["kb_content_fixes"]) + len(plan_json["prompt_and_abstention_fixes"]) == 2

    plan_md = await client.get(
        f"{EVAL_BASE}/{base_run_id}/remediation-plan?format=markdown", headers=auth_headers
    )
    assert plan_md.status_code == 200
    assert "BB-1" in plan_md.text

    plan_csv = await client.get(
        f"{EVAL_BASE}/{base_run_id}/remediation-plan?format=csv", headers=auth_headers
    )
    assert plan_csv.status_code == 200
    assert "BB-2" in plan_csv.text

    # 5. 二次整改后 BYO 复测 & Compare 对比：BB-1 修复（fixed），BB-3 回退（regressed）
    cand_resp = await client.post(
        f"{EVAL_BASE}/import-traces",
        headers=auth_headers,
        json={
            "dataset_version_id": str(version.id),
            "include_retrieval_metrics": False,
            "judge_metrics": ["answer_correctness", "answer_relevancy"],
            "source_label": "customer_prod_v2",
            "traces": [
                {"item_key": "BB-1", "answer": "签收后 7天 内可退货。"},
                {"item_key": "BB-2", "answer": "当前文档未提及，无法提供后台密码。"},
                {"item_key": "BB-3", "answer": "30天随便写错（回归测试用）。"},
            ],
        },
    )
    assert cand_resp.status_code == 202, cand_resp.text
    cand_run_id = cand_resp.json()["run_id"]
    exec_cand = await execute_run(db_session, uuid.UUID(cand_run_id))
    assert exec_cand["status"] == "completed"

    cmp_resp = await client.get(
        f"{EVAL_BASE}/compare?baseline_run_id={base_run_id}&candidate_run_id={cand_run_id}",
        headers=auth_headers,
    )
    assert cmp_resp.status_code == 200, cmp_resp.text
    cmp = cmp_resp.json()
    assert cmp["summary"]["fixed_count"] == 2
    assert cmp["summary"]["regressed_count"] == 1
    assert {row["item_key"] for row in cmp["fixed"]} == {"BB-1", "BB-2"}
    assert cmp["regressed"][0]["item_key"] == "BB-3"
