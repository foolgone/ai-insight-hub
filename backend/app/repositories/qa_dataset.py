"""``qa_datasets`` 仓储：数据集 / 版本 / 条目的读写。

只负责 SQL；「发布后不可变」「导入校验」「checksum」等规则在
``app.services.qa_dataset_service``。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence

from sqlalchemy import Select, and_, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.pagination import PaginationParams
from app.models import (
    CleanedData,
    DataSource,
    KnowledgeBase,
    QaDataset,
    QaDatasetItem,
    QaDatasetVersion,
    RagEvaluationResult,
    RagEvaluationRun,
)
from app.repositories.pagination import paginate
from app.schemas.base import Pagination

SORTABLE: Mapping[str, InstrumentedAttribute] = {
    "created_at": QaDataset.created_at,
    "name": QaDataset.name,
}

ITEM_SORTABLE: Mapping[str, InstrumentedAttribute] = {
    "created_at": QaDatasetItem.created_at,
    "item_key": QaDatasetItem.item_key,
}


# --------------------------------------------------------------------------- 数据集


async def add_dataset(session: AsyncSession, dataset: QaDataset) -> QaDataset:
    session.add(dataset)
    await session.flush()
    await session.refresh(dataset)
    return dataset


async def get_dataset(session: AsyncSession, dataset_id: uuid.UUID) -> QaDataset | None:
    return await session.get(QaDataset, dataset_id)


async def get_dataset_by_name(
    session: AsyncSession, user_id: uuid.UUID, name: str
) -> QaDataset | None:
    return await session.scalar(
        select(QaDataset).where(QaDataset.user_id == user_id, QaDataset.name == name)
    )


async def list_datasets(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    keyword: str | None,
    params: PaginationParams,
) -> tuple[list[QaDataset], Pagination]:
    stmt: Select = select(QaDataset)
    if user_id is not None:
        stmt = stmt.where(QaDataset.user_id == user_id)
    if keyword:
        stmt = stmt.where(QaDataset.name.ilike(f"%{keyword}%"))
    return await paginate(session, stmt, params, sortable=SORTABLE)


# --------------------------------------------------------------------------- 版本


async def add_version(session: AsyncSession, version: QaDatasetVersion) -> QaDatasetVersion:
    session.add(version)
    await session.flush()
    await session.refresh(version)
    return version


async def get_version(session: AsyncSession, version_id: uuid.UUID) -> QaDatasetVersion | None:
    return await session.get(QaDatasetVersion, version_id)


async def list_versions(session: AsyncSession, dataset_id: uuid.UUID) -> list[QaDatasetVersion]:
    rows = await session.execute(
        select(QaDatasetVersion)
        .where(QaDatasetVersion.dataset_id == dataset_id)
        .order_by(QaDatasetVersion.version.desc())
    )
    return list(rows.scalars().all())


async def next_version_number(session: AsyncSession, dataset_id: uuid.UUID) -> int:
    current = await session.scalar(
        select(func.coalesce(func.max(QaDatasetVersion.version), 0)).where(
            QaDatasetVersion.dataset_id == dataset_id
        )
    )
    return int(current or 0) + 1


# --------------------------------------------------------------------------- 条目


async def add_items(session: AsyncSession, rows: Sequence[QaDatasetItem]) -> None:
    session.add_all(list(rows))
    await session.flush()


async def get_item(session: AsyncSession, item_id: uuid.UUID) -> QaDatasetItem | None:
    return await session.get(QaDatasetItem, item_id)


async def get_item_by_key(
    session: AsyncSession, version_id: uuid.UUID, item_key: str
) -> QaDatasetItem | None:
    return await session.scalar(
        select(QaDatasetItem).where(
            QaDatasetItem.version_id == version_id,
            QaDatasetItem.item_key == item_key,
        )
    )


async def insert_item_ignore_conflict(session: AsyncSession, item: QaDatasetItem) -> bool:
    """幂等写入单条样本；同 (version_id, item_key) 冲突时跳过，返回是否新插入。"""
    stmt = (
        pg_insert(QaDatasetItem.__table__)  # type: ignore[arg-type]
        .values(
            {
                "version_id": item.version_id,
                "item_key": item.item_key,
                "query": item.query,
                "gold_answer": item.gold_answer,
                "gold_evidence": list(item.gold_evidence or []),
                "category": item.category,
                "difficulty": item.difficulty,
                "source": item.source,
                "split": item.split or "test",
                "metadata": dict(item.item_metadata or {}),
            }
        )
        .on_conflict_do_nothing(index_elements=["version_id", "item_key"])
    )
    result = await session.execute(stmt)
    await session.flush()
    return bool(result.rowcount)


async def get_items_by_ids(
    session: AsyncSession, item_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, QaDatasetItem]:
    ids = list(item_ids)
    if not ids:
        return {}
    rows = await session.execute(select(QaDatasetItem).where(QaDatasetItem.id.in_(ids)))
    return {row.id: row for row in rows.scalars().all()}


async def list_items(
    session: AsyncSession,
    *,
    version_id: uuid.UUID,
    split: str | None,
    category: str | None,
    keyword: str | None,
    params: PaginationParams,
) -> tuple[list[QaDatasetItem], Pagination]:
    stmt: Select = select(QaDatasetItem).where(QaDatasetItem.version_id == version_id)
    if split:
        stmt = stmt.where(QaDatasetItem.split == split)
    if category:
        stmt = stmt.where(QaDatasetItem.category == category)
    if keyword:
        stmt = stmt.where(QaDatasetItem.query.ilike(f"%{keyword}%"))
    if not params.sort:
        stmt = stmt.order_by(QaDatasetItem.item_key.asc())
    return await paginate(session, stmt, params, sortable=ITEM_SORTABLE)


async def list_all_items(session: AsyncSession, version_id: uuid.UUID) -> list[QaDatasetItem]:
    """按 item_key 排序返回全部条目（checksum 与复制版本用，不分页）。"""
    rows = await session.execute(
        select(QaDatasetItem)
        .where(QaDatasetItem.version_id == version_id)
        .order_by(QaDatasetItem.item_key)
    )
    return list(rows.scalars().all())


async def existing_item_keys(session: AsyncSession, version_id: uuid.UUID) -> set[str]:
    rows = await session.execute(
        select(QaDatasetItem.item_key).where(QaDatasetItem.version_id == version_id)
    )
    return set(rows.scalars().all())


async def delete_item(session: AsyncSession, item: QaDatasetItem) -> None:
    await session.delete(item)
    await session.flush()


async def count_items(session: AsyncSession, version_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(QaDatasetItem)
            .where(QaDatasetItem.version_id == version_id)
        )
        or 0
    )


async def counts_by_split(session: AsyncSession, version_id: uuid.UUID) -> dict[str, int]:
    rows = await session.execute(
        select(QaDatasetItem.split, func.count())
        .where(QaDatasetItem.version_id == version_id)
        .group_by(QaDatasetItem.split)
    )
    return {str(split): int(count) for split, count in rows.all()}


async def counts_by_category(
    session: AsyncSession, version_id: uuid.UUID, *, limit: int = 20
) -> dict[str, int]:
    rows = await session.execute(
        select(QaDatasetItem.category, func.count())
        .where(QaDatasetItem.version_id == version_id)
        .group_by(QaDatasetItem.category)
        .order_by(func.count().desc())
        .limit(limit)
    )
    return {str(category or "未分类"): int(count) for category, count in rows.all()}


async def count_with_evidence(session: AsyncSession, version_id: uuid.UUID) -> int:
    """gold_evidence 非空数组的条目数（JSONB 数组长度 > 0）。"""
    return int(
        await session.scalar(
            select(func.count())
            .select_from(QaDatasetItem)
            .where(
                QaDatasetItem.version_id == version_id,
                func.jsonb_array_length(QaDatasetItem.gold_evidence) > 0,
            )
        )
        or 0
    )


async def update_version_counts(
    session: AsyncSession, version: QaDatasetVersion, *, item_count: int
) -> None:
    version.item_count = item_count
    await session.flush()


async def has_evaluation_refs_for_version(session: AsyncSession, version_id: uuid.UUID) -> bool:
    """检查版本或其条目是否被 RAG 评测 Run / Result 引用（受 ON DELETE RESTRICT 保护）。"""
    run_exists = await session.scalar(
        select(RagEvaluationRun.id)
        .where(RagEvaluationRun.dataset_version_id == version_id)
        .limit(1)
    )
    if run_exists is not None:
        return True
    result_exists = await session.scalar(
        select(RagEvaluationResult.id)
        .join(QaDatasetItem, RagEvaluationResult.dataset_item_id == QaDatasetItem.id)
        .where(QaDatasetItem.version_id == version_id)
        .limit(1)
    )
    return result_exists is not None


async def has_evaluation_refs_for_dataset(session: AsyncSession, dataset_id: uuid.UUID) -> bool:
    """检查数据集下任一版本或其条目是否被 RAG 评测 Run / Result 引用。"""
    version_ids = select(QaDatasetVersion.id).where(QaDatasetVersion.dataset_id == dataset_id)
    run_exists = await session.scalar(
        select(RagEvaluationRun.id)
        .where(RagEvaluationRun.dataset_version_id.in_(version_ids))
        .limit(1)
    )
    if run_exists is not None:
        return True
    result_exists = await session.scalar(
        select(RagEvaluationResult.id)
        .join(QaDatasetItem, RagEvaluationResult.dataset_item_id == QaDatasetItem.id)
        .where(QaDatasetItem.version_id.in_(version_ids))
        .limit(1)
    )
    return result_exists is not None


async def delete_version(session: AsyncSession, version: QaDatasetVersion) -> None:
    await session.delete(version)
    await session.flush()


async def delete_dataset(session: AsyncSession, dataset: QaDataset) -> None:
    await session.delete(dataset)
    await session.flush()


async def get_source_datasource(
    session: AsyncSession, datasource_id: uuid.UUID
) -> DataSource | None:
    return await session.get(DataSource, datasource_id)


async def list_active_faqs_for_draft(
    session: AsyncSession,
    datasource_id: uuid.UUID,
    *,
    limit: int,
    min_quality_score: float | None = None,
) -> list[KnowledgeBase]:
    stmt = select(KnowledgeBase).where(
        KnowledgeBase.datasource_id == datasource_id,
        KnowledgeBase.status == "active",
    )
    if min_quality_score is not None:
        stmt = stmt.where(KnowledgeBase.quality_score >= min_quality_score)
    stmt = stmt.order_by(KnowledgeBase.frequency.desc(), KnowledgeBase.created_at.desc()).limit(
        limit
    )
    return list((await session.scalars(stmt)).all())


async def list_cleaned_dialogues_for_draft(
    session: AsyncSession,
    datasource_id: uuid.UUID,
    *,
    limit: int,
    min_quality_score: float | None = None,
) -> list[CleanedData]:
    stmt = select(CleanedData).where(CleanedData.datasource_id == datasource_id)
    if min_quality_score is not None:
        stmt = stmt.where(CleanedData.quality_score >= min_quality_score)
    stmt = stmt.order_by(CleanedData.created_at.desc()).limit(limit)
    return list((await session.scalars(stmt)).all())


async def version_preflight_aggregates(
    session: AsyncSession, version_id: uuid.UUID
) -> tuple[dict[str, tuple[int, int, int]], list[str]]:
    """单次 SQL 按 split 聚合条目数、含参考答案条数、含参考证据条数，并列出非空分类。"""
    has_answer = and_(
        QaDatasetItem.gold_answer.is_not(None),
        func.trim(QaDatasetItem.gold_answer) != "",
    )
    has_evidence = func.jsonb_array_length(QaDatasetItem.gold_evidence) > 0
    rows = (
        await session.execute(
            select(
                QaDatasetItem.split,
                func.count().label("total"),
                func.count().filter(has_answer).label("with_answer"),
                func.count().filter(has_evidence).label("with_evidence"),
            )
            .where(QaDatasetItem.version_id == version_id)
            .group_by(QaDatasetItem.split)
        )
    ).all()
    by_split = {
        str(split): (int(total or 0), int(with_answer or 0), int(with_evidence or 0))
        for split, total, with_answer, with_evidence in rows
    }
    cat_rows = (
        (
            await session.execute(
                select(QaDatasetItem.category)
                .where(
                    QaDatasetItem.version_id == version_id,
                    QaDatasetItem.category.is_not(None),
                    func.trim(QaDatasetItem.category) != "",
                )
                .distinct()
                .order_by(QaDatasetItem.category.asc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    return by_split, [str(cat).strip() for cat in cat_rows if str(cat).strip()]


__all__: list[str] = [
    "ITEM_SORTABLE",
    "SORTABLE",
    "add_dataset",
    "add_items",
    "add_version",
    "count_items",
    "count_with_evidence",
    "counts_by_category",
    "counts_by_split",
    "delete_dataset",
    "delete_item",
    "delete_version",
    "existing_item_keys",
    "get_dataset",
    "get_dataset_by_name",
    "get_item",
    "get_item_by_key",
    "get_items_by_ids",
    "get_source_datasource",
    "get_version",
    "has_evaluation_refs_for_dataset",
    "has_evaluation_refs_for_version",
    "insert_item_ignore_conflict",
    "list_active_faqs_for_draft",
    "list_all_items",
    "list_cleaned_dialogues_for_draft",
    "list_datasets",
    "list_items",
    "list_versions",
    "next_version_number",
    "update_version_counts",
    "version_preflight_aggregates",
]
