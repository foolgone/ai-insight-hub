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
    QaDataset,
    QaDatasetItem,
    QaDatasetVersion,
    RagEvaluationResult,
    RagEvaluationRun,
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


async def get_qa_dataset(session: AsyncSession, dataset_id: uuid.UUID) -> QaDataset | None:
    return await session.get(QaDataset, dataset_id)


async def add_qa_dataset(session: AsyncSession, dataset: QaDataset) -> QaDataset:
    session.add(dataset)
    await session.flush()
    return dataset


async def delete_qa_dataset(session: AsyncSession, dataset: QaDataset) -> None:
    await session.delete(dataset)
    await session.flush()


async def get_qa_version(session: AsyncSession, version_id: uuid.UUID) -> QaDatasetVersion | None:
    return await session.get(QaDatasetVersion, version_id)


async def add_qa_version(session: AsyncSession, version: QaDatasetVersion) -> QaDatasetVersion:
    session.add(version)
    await session.flush()
    return version


async def get_qa_item(session: AsyncSession, item_id: uuid.UUID) -> QaDatasetItem | None:
    return await session.get(QaDatasetItem, item_id)


async def add_qa_item(session: AsyncSession, item: QaDatasetItem) -> QaDatasetItem:
    session.add(item)
    await session.flush()
    return item


async def get_rag_run(session: AsyncSession, run_id: uuid.UUID) -> RagEvaluationRun | None:
    return await session.get(RagEvaluationRun, run_id)


async def add_rag_run(session: AsyncSession, run: RagEvaluationRun) -> RagEvaluationRun:
    session.add(run)
    await session.flush()
    return run


async def delete_rag_run(session: AsyncSession, run: RagEvaluationRun) -> None:
    await session.delete(run)
    await session.flush()


async def get_rag_result(session: AsyncSession, result_id: uuid.UUID) -> RagEvaluationResult | None:
    return await session.get(RagEvaluationResult, result_id)


async def add_rag_result(session: AsyncSession, result: RagEvaluationResult) -> None:
    session.add(result)
    await session.flush()


async def update_datasource_statistics(
    session: AsyncSession, datasource: DataSource, statistics: dict[str, Any]
) -> None:
    datasource.statistics = statistics
    await session.flush()
