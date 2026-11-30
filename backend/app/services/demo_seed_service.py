"""管理员一键演示数据 Seed 与重置服务（P1）。

安全与隔离约定：
- 按 ``uuid5(DEMO_NAMESPACE, f"tenant:{tenant_id}:datasource")`` 确定性生成演示数据源 ID；
- 重置仅删除当前租户的演示数据源（外键级联清理关联数据），绝不触碰其他业务数据；
- 幂等补齐：重复调用不会产生重复记录；不调用外部 LLM。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import tenant_id_for_write
from app.models import (
    AnalysisResult,
    CleanedData,
    DataSource,
    KnowledgeBase,
    RawData,
    Report,
    User,
)
from app.repositories import demo_seed as repo
from app.schemas.demo_seed import DemoResetResponse, DemoSeedResponse
from app.services import storage_service

DEMO_NAMESPACE = uuid.UUID("00000000-0000-0000-0000-000000000010")
DEMO_DATASOURCE_NAME = "电商客服示例数据集（演示）"

DEMO_DIALOGUES: tuple[tuple[str, str, float], ...] = (
    ("订单什么时候发货？", "您好，订单一般在付款后 48 小时内发出，节假日顺延 1-2 天。", 88.0),
    ("我要退款", "您好，退款申请会在 3-5 个工作日内处理，请稍等。", 72.0),
    ("产品有质量保证吗？", "我们所有产品均提供一年质保，请放心购买。", 91.0),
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

    if reset:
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
    first_cleaned_id: uuid.UUID | None = None
    for index, (user_message, ai_response, score) in enumerate(DEMO_DIALOGUES, start=1):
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
                timestamp=base_time + timedelta(minutes=index),
                user_message=user_message,
                ai_response=ai_response,
                metadata_={"agent": "cleaning_agent", "demo": True},
                quality_score=score,
                issues=[],
            )
            await repo.add_cleaned_data(session, cleaned)
        if first_cleaned_id is None:
            first_cleaned_id = cleaned.id

    analysis_id = uuid.uuid5(ds_id, "analysis-quality-1")
    if await repo.get_analysis(session, analysis_id) is None:
        await repo.add_analysis(
            session,
            AnalysisResult(
                id=analysis_id,
                tenant_id=tenant_id,
                datasource_id=ds_id,
                data_id=first_cleaned_id or uuid.uuid5(ds_id, "dialogue-1"),
                analysis_type="quality",
                result={
                    "overall_score": 83.7,
                    "dimensions": {
                        "accuracy": 86,
                        "completeness": 80,
                        "politeness": 90,
                        "efficiency": 78,
                        "compliance": 85,
                    },
                    "summary": "服务应答整体规范，退款时效表述可更具体。",
                    "issues": ["退款处理时效未给出明确工作日上限"],
                },
                agent_name="evaluation_agent",
                agent_version="v1.0.0",
                ai_model="deepseek-flash",
                confidence=0.86,
                processing_duration=1.2,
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
            "# 电商客服质量综合报告（示例）\n\n"
            "## 质量概览\n\n平均 83.7 分，好评率 67%。\n\n"
            "## 主要问题\n\n退款时效表述模糊；发票类问题缺少标准答案。\n\n"
            "## 建议\n\n补充退款时效 FAQ；将专票问题纳入知识库。\n"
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
                    "summary": "整体质量 83.7 分；退款时效与专票问答为主要短板。",
                    "sections": [
                        {"title": "质量概览", "content": "平均 83.7 分，好评率 67%。"},
                        {
                            "title": "主要问题",
                            "content": "退款时效表述模糊；发票类问题缺少标准答案。",
                        },
                        {
                            "title": "建议",
                            "content": "补充退款时效 FAQ；将专票问题纳入知识库。",
                        },
                    ],
                },
                config={},
                generation_duration=2.4,
                completed_at=_now_naive(),
            ),
        )

    statistics = dict(datasource.statistics or {})
    statistics.update(
        {
            "total_records": len(DEMO_DIALOGUES),
            "cleaned_records": len(DEMO_DIALOGUES),
            "quality_score_avg": round(
                sum(score for _, _, score in DEMO_DIALOGUES) / len(DEMO_DIALOGUES), 2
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
        analyses=1,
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
    existing = await repo.get_datasource(session, ds_id)
    if existing is None:
        return DemoResetResponse(datasource_id=ds_id, deleted=False)
    await repo.delete_datasource(session, existing)
    return DemoResetResponse(datasource_id=ds_id, deleted=True)
