"""演示数据仓储（SQL 唯一入口，严守分层契约）。"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AnalysisResult,
    CleanedData,
    DataSource,
    KnowledgeBase,
    RawData,
    Report,
    Task,
)


async def get_datasource(session: AsyncSession, datasource_id: uuid.UUID) -> DataSource | None:
    return await session.get(DataSource, datasource_id)


async def add_datasource(session: AsyncSession, datasource: DataSource) -> DataSource:
    session.add(datasource)
    await session.flush()
    return datasource


async def delete_datasource(session: AsyncSession, datasource: DataSource) -> None:
    await session.delete(datasource)
    await session.flush()


async def get_raw_data(session: AsyncSession, raw_id: uuid.UUID) -> RawData | None:
    return await session.get(RawData, raw_id)


async def add_raw_data(session: AsyncSession, raw: RawData) -> RawData:
    session.add(raw)
    await session.flush()
    return raw


async def get_cleaned_by_dialogue(
    session: AsyncSession, dialogue_id: uuid.UUID
) -> CleanedData | None:
    return await session.scalar(select(CleanedData).where(CleanedData.dialogue_id == dialogue_id))


async def add_cleaned_data(session: AsyncSession, cleaned: CleanedData) -> None:
    session.add(cleaned)
    await session.flush()


async def get_analysis(session: AsyncSession, analysis_id: uuid.UUID) -> AnalysisResult | None:
    return await session.get(AnalysisResult, analysis_id)


async def add_analysis(session: AsyncSession, analysis: AnalysisResult) -> None:
    session.add(analysis)
    await session.flush()


async def get_knowledge(session: AsyncSession, knowledge_id: uuid.UUID) -> KnowledgeBase | None:
    return await session.get(KnowledgeBase, knowledge_id)


async def add_knowledge(session: AsyncSession, knowledge: KnowledgeBase) -> None:
    session.add(knowledge)
    await session.flush()


async def get_report(session: AsyncSession, report_id: uuid.UUID) -> Report | None:
    return await session.get(Report, report_id)


async def add_report(session: AsyncSession, report: Report) -> None:
    session.add(report)
    await session.flush()


async def get_task(session: AsyncSession, task_id: uuid.UUID) -> Task | None:
    return await session.get(Task, task_id)


async def add_task(session: AsyncSession, task: Task) -> None:
    session.add(task)
    await session.flush()


async def update_datasource_statistics(
    session: AsyncSession, datasource: DataSource, statistics: dict[str, Any]
) -> None:
    datasource.statistics = statistics
    await session.flush()
