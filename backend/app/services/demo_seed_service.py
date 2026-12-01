"""管理员一键演示数据 Seed 与重置服务（P1）。

安全与隔离约定：
- 按 ``uuid5(DEMO_NAMESPACE, f"tenant:{tenant_id}:datasource")`` 确定性生成演示数据源 ID；
- 重置仅删除当前租户的演示数据源（外键级联清理关联数据），绝不触碰其他业务数据；
- 幂等补齐：重复调用不会产生重复记录；不调用外部 LLM。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import tenant_id_for_write
from app.models import (
    AnalysisResult,
    CleanedData,
    DataSource,
    KnowledgeBase,
    QaDataset,
    QaDatasetItem,
    QaDatasetVersion,
    RagEvaluationResult,
    RagEvaluationRun,
    RawData,
    Report,
    Task,
    User,
)
from app.repositories import demo_seed as repo
from app.schemas.demo_seed import DemoResetResponse, DemoSeedResponse
from app.services import storage_service

DEMO_NAMESPACE = uuid.UUID("00000000-0000-0000-0000-000000000010")
DEMO_DATASOURCE_NAME = "电商客服示例数据集（演示）"
DEMO_QA_DATASET_NAME = "电商客服标准评测集（演示）"

DEMO_DIALOGUES: tuple[tuple[str, str, float, list[str]], ...] = (
    (
        "订单什么时候发货？",
        "您好，订单一般在付款后 48 小时内发出，节假日顺延 1-2 天。",
        88.0,
        [],
    ),
    (
        "我要退款",
        "您好，退款申请会尽快处理，请稍等。",
        64.0,
        ["退款时效表述模糊", "未提供退款进度查询方式"],
    ),
    (
        "产品有质量保证吗？",
        "我们所有产品均提供一年质保，请放心购买。",
        91.0,
        [],
    ),
)

DEMO_ANALYSES: tuple[dict[str, Any], ...] = (
    {
        "key": "analysis-quality-1",
        "overall_score": 88.0,
        "needs_review": False,
        "quality_level": "good",
        "dimensions": {
            "accuracy": {"score": 90, "issues": []},
            "completeness": {"score": 84, "issues": ["未补充物流单号查询路径"]},
            "hallucination": {"score": 92, "issues": []},
            "tone": {"score": 88, "issues": []},
            "compliance": {"score": 86, "issues": []},
        },
        "suggestions": ["建议在回复中附上「订单详情页查看物流单号」的指引，减少二次追问。"],
        "confidence": 0.91,
    },
    {
        "key": "analysis-quality-2",
        "overall_score": 64.0,
        "needs_review": True,
        "quality_level": "poor",
        "dimensions": {
            "accuracy": {"score": 70, "issues": ["未明确说明退款审核与到账周期"]},
            "completeness": {
                "score": 52,
                "issues": ["未告知退款处理时效（3-5 个工作日）", "未提供退款进度查询入口"],
            },
            "hallucination": {"score": 82, "issues": []},
            "tone": {"score": 68, "issues": ["回复偏敷衍，缺少安抚话术"]},
            "compliance": {"score": 55, "issues": ["缺少退货/退款前置核验步骤说明"]},
        },
        "suggestions": [
            "明确告知退款审核通过后 3-5 个工作日原路退回，避免使用「尽快」等模糊表述。",
            "主动引导用户在「我的订单 → 售后进度」查看实时状态，并致歉安抚情绪。",
        ],
        "confidence": 0.88,
    },
    {
        "key": "analysis-quality-3",
        "overall_score": 91.0,
        "needs_review": False,
        "quality_level": "excellent",
        "dimensions": {
            "accuracy": {"score": 92, "issues": []},
            "completeness": {"score": 88, "issues": []},
            "hallucination": {"score": 95, "issues": []},
            "tone": {"score": 90, "issues": []},
            "compliance": {"score": 90, "issues": []},
        },
        "suggestions": ["可在质保说明后补充「支持 7 天无理由退换」以进一步提升下单信心。"],
        "confidence": 0.93,
    },
)

DEMO_FAQS: tuple[tuple[str, str, str], ...] = (
    ("订单什么时候发货？", "付款后 48 小时内发出，节假日顺延 1-2 天。", "物流"),
    ("退款多久到账？", "审核通过后 3-5 个工作日原路退回。", "售后"),
    ("产品有质保吗？", "所有产品提供一年质保。", "售后"),
)


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def demo_datasource_id_for(tenant_id: uuid.UUID) -> uuid.UUID:
    return uuid.uuid5(DEMO_NAMESPACE, f"tenant:{tenant_id}:datasource")


async def seed_demo_data(
    session: AsyncSession,
    *,
    user: User,
    reset: bool = False,
) -> DemoSeedResponse:
    tenant_id = tenant_id_for_write(user)
    ds_id = demo_datasource_id_for(tenant_id)

    qa_dataset_id = uuid.uuid5(DEMO_NAMESPACE, f"tenant:{tenant_id}:qa-dataset")
    rag_run_1_id = uuid.uuid5(DEMO_NAMESPACE, f"tenant:{tenant_id}:rag-run-1")
    rag_run_2_id = uuid.uuid5(DEMO_NAMESPACE, f"tenant:{tenant_id}:rag-run-2")

    if reset:
        for run_id in (rag_run_2_id, rag_run_1_id):
            existing_run = await repo.get_rag_run(session, run_id)
            if existing_run is not None:
                await repo.delete_rag_run(session, existing_run)
        existing_qa = await repo.get_qa_dataset(session, qa_dataset_id)
        if existing_qa is not None:
            await repo.delete_qa_dataset(session, existing_qa)
        existing = await repo.get_datasource(session, ds_id)
        if existing is not None:
            await repo.delete_datasource(session, existing)

    datasource = await repo.get_datasource(session, ds_id)
    if datasource is None:
        datasource = await repo.add_datasource(
            session,
            DataSource(
                id=ds_id,
                tenant_id=tenant_id,
                user_id=user.id,
                name=DEMO_DATASOURCE_NAME,
                description="管理员一键初始化的 AI 客服演示数据，含清洗结果、质量评估、知识库与报告",
                type="customer_service",
                status="active",
                workflow_status="ready",
            ),
        )

    base_time = _now_naive() - timedelta(days=1)
    cleaned_ids: list[uuid.UUID] = []
    for index, (user_message, ai_response, score, issues) in enumerate(DEMO_DIALOGUES, start=1):
        raw_id = uuid.uuid5(ds_id, f"raw-{index}")
        raw = await repo.get_raw_data(session, raw_id)
        if raw is None:
            raw = await repo.add_raw_data(
                session,
                RawData(
                    id=raw_id,
                    tenant_id=tenant_id,
                    datasource_id=ds_id,
                    raw_content={"format": "txt", "content": f"{user_message}\n{ai_response}"},
                    status="completed",
                    processed_at=base_time,
                ),
            )

        dialogue_id = uuid.uuid5(ds_id, f"dialogue-{index}")
        cleaned = await repo.get_cleaned_by_dialogue(session, dialogue_id)
        if cleaned is None:
            cleaned = CleanedData(
                tenant_id=tenant_id,
                datasource_id=ds_id,
                raw_data_id=raw.id,
                dialogue_id=dialogue_id,
                timestamp=base_time + timedelta(minutes=index * 15),
                user_message=user_message,
                ai_response=ai_response,
                metadata_={"agent": "cleaning_agent", "demo": True},
                quality_score=score,
                issues=list(issues),
            )
            await repo.add_cleaned_data(session, cleaned)
        cleaned_ids.append(cleaned.id)

    for index, spec in enumerate(DEMO_ANALYSES):
        analysis_id = uuid.uuid5(ds_id, str(spec["key"]))
        if await repo.get_analysis(session, analysis_id) is None:
            target_cleaned_id = (
                cleaned_ids[index]
                if index < len(cleaned_ids)
                else uuid.uuid5(ds_id, f"dialogue-{index + 1}")
            )
            await repo.add_analysis(
                session,
                AnalysisResult(
                    id=analysis_id,
                    tenant_id=tenant_id,
                    datasource_id=ds_id,
                    data_id=target_cleaned_id,
                    analysis_type="quality",
                    result={
                        "overall_score": spec["overall_score"],
                        "needs_review": spec["needs_review"],
                        "quality_level": spec["quality_level"],
                        "dimensions": spec["dimensions"],
                        "suggestions": spec["suggestions"],
                    },
                    agent_name="evaluation_agent",
                    agent_version="v1.0.0",
                    ai_model="deepseek-flash",
                    confidence=float(spec["confidence"]),
                    processing_duration=1.2,
                ),
            )

    demo_insight_result = {
        "intent_distribution": {
            "物流发货咨询": 14,
            "退款与售后进度": 11,
            "商品质保与退换": 8,
            "发票与开票流程": 7,
            "优惠活动咨询": 5,
        },
        "sentiment_distribution": {
            "正面": 0.42,
            "中性": 0.38,
            "负面": 0.20,
        },
        "top_questions": [
            {"question": "订单什么时候发货？", "frequency": 14, "category": "物流"},
            {"question": "我要退款，多久能到账？", "frequency": 11, "category": "售后"},
            {"question": "可以开增值税专票吗？", "frequency": 7, "category": "发票"},
            {"question": "产品有质量保证吗？", "frequency": 6, "category": "质保"},
        ],
        "pain_points": [
            {
                "issue": "退款处理时效与到账周期表述模糊",
                "frequency": 11,
                "severity": "high",
                "suggestions": "在退款标准话术中明确「审核通过后 3-5 个工作日原路退回」，并附上订单售后进度查询入口。",
            },
            {
                "issue": "专票开具政策缺少知识库标准回复",
                "frequency": 7,
                "severity": "medium",
                "suggestions": "将「专票开具条件、税率与寄送周期」补充入知识库 FAQ，减少人工转接。",
            },
            {
                "issue": "发货说明未附物流单号查询指引",
                "frequency": 5,
                "severity": "low",
                "suggestions": "在 48 小时发货说明后追加「可在我的订单查看实时物流轨迹」。",
            },
        ],
        "emerging_topics": ["专票开具", "节假日顺延发货", "售后进度自助查询", "一年质保范围"],
    }

    demo_tasks = (
        (
            "task-clean-1",
            "clean",
            base_time - timedelta(days=2),
            1.8,
            {"demo": True, "processed": len(DEMO_DIALOGUES)},
        ),
        (
            "task-evaluate-1",
            "evaluate",
            base_time - timedelta(days=1),
            3.4,
            {"demo": True, "processed": len(DEMO_DIALOGUES)},
        ),
        (
            "task-extract-1",
            "extract",
            base_time - timedelta(hours=12),
            2.1,
            {"demo": True, "processed": len(DEMO_DIALOGUES)},
        ),
        ("task-analyze-1", "analyze", base_time - timedelta(hours=6), 2.8, demo_insight_result),
        (
            "task-report-1",
            "report",
            base_time - timedelta(hours=2),
            2.4,
            {"demo": True, "processed": len(DEMO_DIALOGUES)},
        ),
    )
    for task_key, task_type, started_at, duration, task_result in demo_tasks:
        task_id = uuid.uuid5(ds_id, task_key)
        if await repo.get_task(session, task_id) is None:
            completed_at = started_at + timedelta(seconds=duration)
            await repo.add_task(
                session,
                Task(
                    id=task_id,
                    tenant_id=tenant_id,
                    user_id=user.id,
                    datasource_id=ds_id,
                    task_type=task_type,
                    status="completed",
                    progress=100,
                    current_step="completed",
                    result=task_result,
                    started_at=started_at,
                    completed_at=completed_at,
                    duration=duration,
                    created_at=started_at,
                ),
            )

    for index, (question, answer, category) in enumerate(DEMO_FAQS, start=1):
        faq_id = uuid.uuid5(ds_id, f"faq-{index}")
        if await repo.get_knowledge(session, faq_id) is None:
            await repo.add_knowledge(
                session,
                KnowledgeBase(
                    id=faq_id,
                    tenant_id=tenant_id,
                    datasource_id=ds_id,
                    question=question,
                    answer=answer,
                    category=category,
                    frequency=index,
                    quality_score=88.0,
                    confidence=0.9,
                    source="extracted",
                    is_seed=True,
                ),
            )

    gap_id = uuid.uuid5(ds_id, "faq-gap-1")
    if await repo.get_knowledge(session, gap_id) is None:
        await repo.add_knowledge(
            session,
            KnowledgeBase(
                id=gap_id,
                tenant_id=tenant_id,
                datasource_id=ds_id,
                question="可以开专票吗？",
                answer="（待补充）",
                category="发票",
                frequency=12,
                quality_score=40.0,
                confidence=0.2,
                source="manual",
                status="needs_review",
            ),
        )

    report_id = uuid.uuid5(ds_id, "report-comprehensive-1")
    if await repo.get_report(session, report_id) is None:
        markdown = (
            "# 电商客服质量综合分析报告（示例）\n\n"
            "## 1. 核心指标概览\n\n"
            "| 指标 | 数值 | 说明 |\n"
            "| :--- | :---: | :--- |\n"
            "| 评估对话总数 | 3 条 | 覆盖发货、退款、质保三类高频场景 |\n"
            "| 平均综合得分 | 81.0 分 | 优秀 1 条 / 良好 1 条 / 待复核 1 条 |\n"
            "| 待人工复核占比 | 33.3% | 退款场景因时效模糊触发复核阈值（< 70 分） |\n"
            "| 知识库条目 / 盲区 | 3 条 FAQ / 1 项盲区 | 「专票开具」咨询高频出现但缺少标准回复 |\n\n"
            "## 2. 五维质量表现\n\n"
            "- **准确性（84.0）**：发货与质保口径清晰，退款时效未给出具体工作日承诺。\n"
            "- **完整性（74.7）**：退款场景缺少进度查询路径与前置核验说明，拉低整体均分。\n"
            "- **低幻觉（89.7）**：未出现编造政策或虚构承诺的情况，表现稳定。\n"
            "- **语气礼貌（82.0）**：常规咨询态度友好，售后场景安抚话术偏弱。\n"
            "- **合规性（77.0）**：退款流程需补充核验订单号与原路退回规则提示。\n\n"
            "## 3. 典型 Badcase 与知识盲区\n\n"
            "- **待复核 Badcase（64.0 分）**：用户提问「我要退款」，AI 仅回复「会尽快处理，请稍等」，"
            "缺少 3-5 个工作日到账周期与售后进度查询指引。\n"
            "- **高频知识盲区**：用户咨询「可以开专票吗？」累计出现 12 次，当前知识库无对应条目。\n\n"
            "## 4. 下一步改进建议\n\n"
            "1. **补齐退款标准话术**：明确「审核通过后 3-5 个工作日原路退回」并附上「我的订单 → 售后进度」入口。\n"
            "2. **完善专票 FAQ**：在知识库中补充专票开具条件、税率与寄送周期，消除 12 次高频盲区。\n"
            "3. **纳入回归评测集**：将本次低分退款案例沉淀为 QA 数据集条目，持续追踪策略优化后的得分变化。\n"
        )
        stored = storage_service.save_bytes(
            markdown.encode(),
            object_name=f"tenant/{tenant_id}/reports/{report_id}.md",
            content_type="text/markdown",
        )
        await repo.add_report(
            session,
            Report(
                id=report_id,
                tenant_id=tenant_id,
                datasource_id=ds_id,
                user_id=user.id,
                title="电商客服质量综合报告（示例）",
                report_type="comprehensive",
                format="markdown",
                status="completed",
                file_path=stored.object_name,
                file_size=stored.size,
                data={
                    "summary": "平均综合得分 81.0 分；退款时效表述模糊与专票知识盲区为主要改进项。",
                    "sections": [
                        {"title": "核心指标概览", "content": "评估 3 条样本，平均 81.0 分，待人工复核 1 条。"},
                        {
                            "title": "典型 Badcase 与知识盲区",
                            "content": "退款时效表述模糊（64 分）；专票咨询 12 次缺少标准 FAQ。",
                        },
                        {
                            "title": "改进建议",
                            "content": "补充退款时效与进度查询话术；新增专票 FAQ 并纳入回归评测。",
                        },
                    ],
                },
                config={},
                generation_duration=2.4,
                completed_at=_now_naive(),
            ),
        )

    # 演示 QA 数据集（v1 已发布用于 RAG 评测 + v2 草稿用于 Badcase 一键沉淀闭环）
    qa_dataset = await repo.get_qa_dataset(session, qa_dataset_id)
    if qa_dataset is None:
        qa_dataset = await repo.add_qa_dataset(
            session,
            QaDataset(
                id=qa_dataset_id,
                tenant_id=tenant_id,
                user_id=user.id,
                name=DEMO_QA_DATASET_NAME,
                description="预置电商客服标准问答评测集（v1 已发布用于 RAG 回归评测，v2 草稿可直接承接质检 Badcase）",
                source_type="conv",
            ),
        )

    qa_v1_id = uuid.uuid5(qa_dataset_id, "version-1")
    qa_v2_id = uuid.uuid5(qa_dataset_id, "version-2")
    qa_v1_checksum = "demo-v1-checksum-00000000000000000000000000000000000000000000001"
    if await repo.get_qa_version(session, qa_v1_id) is None:
        await repo.add_qa_version(
            session,
            QaDatasetVersion(
                id=qa_v1_id,
                tenant_id=tenant_id,
                dataset_id=qa_dataset_id,
                version=1,
                status="published",
                item_count=3,
                checksum=qa_v1_checksum,
                note="电商客服核心高频场景基线版（发货 / 退款 / 质保）",
                published_at=base_time - timedelta(days=2),
                created_at=base_time - timedelta(days=2),
            ),
        )
    if await repo.get_qa_version(session, qa_v2_id) is None:
        await repo.add_qa_version(
            session,
            QaDatasetVersion(
                id=qa_v2_id,
                tenant_id=tenant_id,
                dataset_id=qa_dataset_id,
                version=2,
                status="draft",
                item_count=1,
                note="迭代草稿：待补充专票与质检 Badcase",
                created_at=base_time - timedelta(hours=12),
            ),
        )

    demo_v1_items = (
        (
            "DEMO-001",
            "订单什么时候发货？",
            "订单一般在付款后 48 小时内发出，节假日顺延 1-2 天，可在我的订单查看物流单号。",
            "物流",
        ),
        (
            "DEMO-002",
            "我要退款，多久能到账？",
            "退款审核通过后 3-5 个工作日原路退回，可在「我的订单 → 售后进度」查看实时状态。",
            "售后",
        ),
        (
            "DEMO-003",
            "产品有质量保证吗？",
            "所有商品提供一年质保，并支持 7 天无理由退换。",
            "质保",
        ),
    )
    v1_item_ids: list[uuid.UUID] = []
    for item_key, query_text, gold_answer, category in demo_v1_items:
        item_id = uuid.uuid5(qa_v1_id, item_key)
        v1_item_ids.append(item_id)
        if await repo.get_qa_item(session, item_id) is None:
            await repo.add_qa_item(
                session,
                QaDatasetItem(
                    id=item_id,
                    tenant_id=tenant_id,
                    version_id=qa_v1_id,
                    item_key=item_key,
                    query=query_text,
                    gold_answer=gold_answer,
                    gold_evidence=[
                        {
                            "document_id": "demo-kb",
                            "chunk_id": item_key.lower(),
                            "evidence_text": gold_answer,
                        }
                    ],
                    category=category,
                    difficulty="medium",
                    source="demo_seed",
                    split="test",
                ),
            )

    v2_item_id = uuid.uuid5(qa_v2_id, "DEMO-004")
    if await repo.get_qa_item(session, v2_item_id) is None:
        await repo.add_qa_item(
            session,
            QaDatasetItem(
                id=v2_item_id,
                tenant_id=tenant_id,
                version_id=qa_v2_id,
                item_key="DEMO-004",
                query="可以开增值税专票吗？",
                gold_answer="支持开具增值税专用发票，订单签收后在订单详情页提交开票信息，3 个工作日内开出。",
                gold_evidence=[],
                category="发票",
                difficulty="medium",
                source="demo_seed",
                split="test",
            ),
        )

    # 2 条已完成演示 RAG 评测 Run（呈现 F/C/R 指标提升趋势，且支持直接 Run 对比）
    demo_rag_runs = (
        (
            rag_run_1_id,
            base_time - timedelta(days=2),
            {"top_k": 3, "threshold": 0.65},
            {"faithfulness": 0.78, "answer_correctness": 0.74, "answer_relevancy": 0.80},
            [
                (0.82, 0.78, 0.85),
                (0.66, 0.60, 0.70),
                (0.86, 0.84, 0.85),
            ],
        ),
        (
            rag_run_2_id,
            base_time - timedelta(hours=8),
            {"top_k": 5, "threshold": 0.60},
            {"faithfulness": 0.89, "answer_correctness": 0.87, "answer_relevancy": 0.91},
            [
                (0.92, 0.90, 0.94),
                (0.82, 0.80, 0.85),
                (0.93, 0.91, 0.94),
            ],
        ),
    )
    for run_id, run_time, retrieval_cfg, metric_means, item_scores in demo_rag_runs:
        if await repo.get_rag_run(session, run_id) is None:
            judge_cfg = {"model": "deepseek-chat", "prompt_version": "v1.0.0"}
            aggregate = {
                "metrics": {
                    name: {
                        "mean": mean_val,
                        "evaluated": len(v1_item_ids),
                        "invalid": 0,
                        "failed": 0,
                        "skipped": 0,
                        "coverage": 1.0,
                        "skip_reasons": {},
                    }
                    for name, mean_val in metric_means.items()
                }
            }
            await repo.add_rag_run(
                session,
                RagEvaluationRun(
                    id=run_id,
                    tenant_id=tenant_id,
                    user_id=user.id,
                    dataset_id=qa_dataset_id,
                    dataset_name=DEMO_QA_DATASET_NAME,
                    dataset_version_id=qa_v1_id,
                    dataset_checksum=qa_v1_checksum,
                    execution_mode="query",
                    adapter="mock",
                    retrieval_config=retrieval_cfg,
                    judge_config=judge_cfg,
                    config_snapshot={
                        "adapter": "mock",
                        "execution_mode": "query",
                        "retrieval_config": retrieval_cfg,
                        "judge_config": judge_cfg,
                    },
                    item_selection={"mode": "all", "item_ids": [str(i) for i in v1_item_ids]},
                    total_items=len(v1_item_ids),
                    completed_items=len(v1_item_ids),
                    evaluated_items=len(v1_item_ids),
                    status="completed",
                    aggregate=aggregate,
                    started_at=run_time,
                    completed_at=run_time + timedelta(seconds=18),
                    last_heartbeat_at=run_time + timedelta(seconds=18),
                    created_at=run_time,
                ),
            )
            metric_names = ("faithfulness", "answer_correctness", "answer_relevancy")
            for idx, item_id in enumerate(v1_item_ids):
                scores_tuple = item_scores[idx]
                for m_idx, metric_name in enumerate(metric_names):
                    res_id = uuid.uuid5(run_id, f"{item_id}:{metric_name}")
                    if await repo.get_rag_result(session, res_id) is None:
                        await repo.add_rag_result(
                            session,
                            RagEvaluationResult(
                                id=res_id,
                                tenant_id=tenant_id,
                                run_id=run_id,
                                dataset_item_id=item_id,
                                metric_name=metric_name,
                                metric_version="v1.0.0",
                                status="evaluated",
                                score=scores_tuple[m_idx],
                                details={"reason": "演示评测结果：回复与知识库标准证据一致。"},
                                judge_config=judge_cfg,
                                latency_ms=420,
                                created_at=run_time + timedelta(seconds=5 + idx),
                            ),
                        )

    statistics = dict(datasource.statistics or {})
    statistics.update(
        {
            "total_records": len(DEMO_DIALOGUES),
            "cleaned_records": len(DEMO_DIALOGUES),
            "quality_score_avg": round(
                sum(score for _, _, score, _ in DEMO_DIALOGUES) / len(DEMO_DIALOGUES), 2
            ),
            "last_processed_at": _now_naive().isoformat(),
        }
    )
    await repo.update_datasource_statistics(session, datasource, statistics)

    return DemoSeedResponse(
        datasource_id=ds_id,
        datasource_name=datasource.name,
        reset=reset,
        dialogues=len(DEMO_DIALOGUES),
        analyses=len(DEMO_ANALYSES),
        faqs=len(DEMO_FAQS) + 1,
        reports=1,
    )


async def reset_demo_data(
    session: AsyncSession,
    *,
    user: User,
) -> DemoResetResponse:
    tenant_id = tenant_id_for_write(user)
    ds_id = demo_datasource_id_for(tenant_id)
    qa_dataset_id = uuid.uuid5(DEMO_NAMESPACE, f"tenant:{tenant_id}:qa-dataset")
    for run_key in ("rag-run-2", "rag-run-1"):
        existing_run = await repo.get_rag_run(
            session, uuid.uuid5(DEMO_NAMESPACE, f"tenant:{tenant_id}:{run_key}")
        )
        if existing_run is not None:
            await repo.delete_rag_run(session, existing_run)
    existing_qa = await repo.get_qa_dataset(session, qa_dataset_id)
    if existing_qa is not None:
        await repo.delete_qa_dataset(session, existing_qa)
    existing = await repo.get_datasource(session, ds_id)
    if existing is None:
        return DemoResetResponse(datasource_id=ds_id, deleted=False)
    await repo.delete_datasource(session, existing)
    return DemoResetResponse(datasource_id=ds_id, deleted=True)
