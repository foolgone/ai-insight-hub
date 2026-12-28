"""``knowledge_base`` 仓储：FAQ 的读写与检索。

去重与状态流转的**规则**留在 ``knowledge_dedup`` / ``knowledge_status``，
这里只负责 SQL。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime

from sqlalchemy import Select, delete, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.pagination import PaginationParams
from app.repositories.pagination import paginate
from app.models import CleanedData, KnowledgeBase
from app.schemas.base import Pagination

SORTABLE: Mapping[str, InstrumentedAttribute] = {
    "frequency": KnowledgeBase.frequency,
    "created_at": KnowledgeBase.created_at,
}


def _filtered(
    stmt: Select,
    *,
    datasource_id: uuid.UUID,
    category: str | None = None,
    min_frequency: int | None = None,
    status: str | None = None,
) -> Select:
    stmt = stmt.where(KnowledgeBase.datasource_id == datasource_id)
    if category:
        stmt = stmt.where(KnowledgeBase.category == category)
    if min_frequency is not None:
        stmt = stmt.where(KnowledgeBase.frequency >= min_frequency)
    if status:
        stmt = stmt.where(KnowledgeBase.status == status)
    return stmt


async def list_for_datasource(
    session: AsyncSession,
    datasource_id: uuid.UUID,
    *,
    params: PaginationParams,
    category: str | None = None,
    min_frequency: int | None = None,
    status: str | None = None,
) -> tuple[list[KnowledgeBase], Pagination]:
    stmt = _filtered(
        select(KnowledgeBase),
        datasource_id=datasource_id,
        category=category,
        min_frequency=min_frequency,
        status=status,
    )
    return await paginate(session, stmt, params, sortable=SORTABLE)


async def get(session: AsyncSession, faq_id: uuid.UUID) -> KnowledgeBase | None:
    return await session.get(KnowledgeBase, faq_id)


async def add(session: AsyncSession, faq: KnowledgeBase) -> KnowledgeBase:
    """写入一条 FAQ（调用方负责 flush/commit）。"""
    session.add(faq)
    return faq


async def add_all(session: AsyncSession, faqs: list[KnowledgeBase]) -> list[KnowledgeBase]:
    session.add_all(faqs)
    return faqs


async def delete_faq(session: AsyncSession, faq: KnowledgeBase) -> None:
    await session.delete(faq)


async def existing_questions(session: AsyncSession, datasource_id: uuid.UUID) -> list[str]:
    """已提取的问题（排除种子数据），供提取 Agent 去重。"""
    rows = (
        (
            await session.execute(
                select(KnowledgeBase.question).where(
                    KnowledgeBase.datasource_id == datasource_id,
                    KnowledgeBase.is_seed.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    return [str(item) for item in rows]


async def nearest_questions(
    session: AsyncSession, datasource_id: uuid.UUID, *, query_vector: Sequence[float], limit: int
) -> list[str]:
    """按向量距离取最相近的已有问题（去重用）。"""
    stmt = (
        select(KnowledgeBase.question)
        .where(
            KnowledgeBase.datasource_id == datasource_id,
            KnowledgeBase.is_seed.is_(False),
            KnowledgeBase.embedding.is_not(None),
        )
        .order_by(KnowledgeBase.embedding.cosine_distance(query_vector))
        .limit(limit)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [str(item) for item in rows]


async def delete_seed(session: AsyncSession, datasource_id: uuid.UUID) -> int:
    """删除种子知识（重新提取前清空）。"""
    result = await session.execute(
        delete(KnowledgeBase).where(
            KnowledgeBase.datasource_id == datasource_id,
            KnowledgeBase.is_seed.is_(True),
        )
    )
    return int(result.rowcount or 0)


async def search(
    session: AsyncSession,
    datasource_id: uuid.UUID,
    *,
    query: str,
    query_vector: Sequence[float] | None,
    limit: int,
    retrieval_mode: str = "hybrid",
    hybrid_alpha: float = 0.6,
) -> list[tuple[KnowledgeBase, float]]:
    """支持纯向量 / 纯关键词 / 混合检索的可调参搜索（P2-3 扩展）。

    - ``keyword`` 或 ``query_vector is None``：纯 ``pg_trgm`` 文本相似度排序；
    - ``vector``：纯向量余弦相似度（``1 - cosine_distance``）；
    - ``hybrid``（默认）：两阶段候选并集上按 ``trigram * (1 - alpha) + vector * alpha`` 融合。
    """
    trigram = func.similarity(KnowledgeBase.question, query)
    mode = retrieval_mode if retrieval_mode in ("hybrid", "vector", "keyword") else "hybrid"
    if mode == "keyword" or query_vector is None:
        stmt = (
            select(KnowledgeBase, trigram.label("similarity"))
            .where(
                KnowledgeBase.datasource_id == datasource_id,
                KnowledgeBase.status == "active",
            )
            .order_by(trigram.desc())
            .limit(limit)
        )
        rows = (await session.execute(stmt)).all()
        return [(faq, float(similarity or 0)) for faq, similarity in rows]

    vector_similarity = 1 - KnowledgeBase.embedding.cosine_distance(query_vector)
    if mode == "vector":
        stmt = (
            select(KnowledgeBase, vector_similarity.label("similarity"))
            .where(
                KnowledgeBase.datasource_id == datasource_id,
                KnowledgeBase.status == "active",
                KnowledgeBase.embedding.is_not(None),
            )
            .order_by(KnowledgeBase.embedding.cosine_distance(query_vector))
            .limit(limit)
        )
        rows = (await session.execute(stmt)).all()
        return [(faq, float(similarity or 0)) for faq, similarity in rows]

    alpha = max(0.0, min(1.0, float(hybrid_alpha)))
    candidate_k = max(limit * 4, 20)
    vec_cte = (
        select(KnowledgeBase.id.label("id"))
        .where(
            KnowledgeBase.datasource_id == datasource_id,
            KnowledgeBase.status == "active",
            KnowledgeBase.embedding.is_not(None),
        )
        .order_by(KnowledgeBase.embedding.cosine_distance(query_vector))
        .limit(candidate_k)
        .cte("vec_candidates")
    )
    trgm_cte = (
        select(KnowledgeBase.id.label("id"))
        .where(
            KnowledgeBase.datasource_id == datasource_id,
            KnowledgeBase.status == "active",
        )
        .order_by(trigram.desc())
        .limit(candidate_k)
        .cte("trgm_candidates")
    )
    candidate_ids = select(vec_cte.c.id).union(select(trgm_cte.c.id)).cte("hybrid_candidates")

    score = trigram * (1.0 - alpha) + func.coalesce(vector_similarity, 0.0) * alpha
    stmt = (
        select(KnowledgeBase, score.label("similarity"))
        .join(candidate_ids, KnowledgeBase.id == candidate_ids.c.id)
        .order_by(score.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    return [(faq, float(similarity or 0)) for faq, similarity in rows]


async def count_by_status(
    session: AsyncSession, datasource_id: uuid.UUID, *, status: str | None = None
) -> int:
    stmt = _filtered(
        select(func.count()).select_from(KnowledgeBase),
        datasource_id=datasource_id,
        status=status,
    )
    return int(await session.scalar(stmt) or 0)


async def count_by_source(
    session: AsyncSession, datasource_id: uuid.UUID, *, status: str = "active"
) -> dict[str, int]:
    rows = (
        await session.execute(
            select(KnowledgeBase.source, func.count())
            .where(
                KnowledgeBase.datasource_id == datasource_id,
                KnowledgeBase.status == status,
            )
            .group_by(KnowledgeBase.source)
        )
    ).all()
    return {str(source): int(count) for source, count in rows}


async def list_active_snippets(
    session: AsyncSession, datasource_id: uuid.UUID, *, limit: int = 5
) -> list[KnowledgeBase]:
    stmt = (
        select(KnowledgeBase)
        .where(
            KnowledgeBase.datasource_id == datasource_id,
            KnowledgeBase.status == "active",
        )
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())


async def coverage_counts_vector(
    session: AsyncSession,
    datasource_id: uuid.UUID,
    *,
    since: datetime,
    max_distance: float,
) -> tuple[int, int]:
    """统计窗口内带向量的对话总数与被启用知识库向量覆盖的条数（LATERAL Top-1 走 HNSW 索引）。"""
    nearest = (
        select(CleanedData.embedding.cosine_distance(KnowledgeBase.embedding).label("dist"))
        .where(
            KnowledgeBase.datasource_id == datasource_id,
            KnowledgeBase.status == "active",
            KnowledgeBase.embedding.is_not(None),
        )
        .order_by(KnowledgeBase.embedding.cosine_distance(CleanedData.embedding))
        .limit(1)
        .lateral("nearest_kb")
    )
    row = (
        await session.execute(
            select(
                func.count().label("total"),
                func.count().filter(nearest.c.dist <= max_distance).label("covered"),
            )
            .select_from(CleanedData)
            .outerjoin(nearest, true())
            .where(
                CleanedData.datasource_id == datasource_id,
                CleanedData.created_at >= since,
                CleanedData.embedding.is_not(None),
            )
        )
    ).one()
    return int(row.total or 0), int(row.covered or 0)


async def coverage_counts_trgm(
    session: AsyncSession,
    datasource_id: uuid.UUID,
    *,
    since: datetime,
    threshold: float,
) -> tuple[int, int]:
    """统计窗口内对话总数与被启用知识库文本相似度（pg_trgm）覆盖的条数。"""
    text_match = (
        select(KnowledgeBase.id)
        .where(
            KnowledgeBase.datasource_id == datasource_id,
            KnowledgeBase.status == "active",
            func.similarity(CleanedData.user_message, KnowledgeBase.question) >= threshold,
        )
        .exists()
    )
    row = (
        await session.execute(
            select(
                func.count().label("total"),
                func.count().filter(text_match).label("covered"),
            ).where(
                CleanedData.datasource_id == datasource_id,
                CleanedData.created_at >= since,
            )
        )
    ).one()
    return int(row.total or 0), int(row.covered or 0)


async def list_ids_for_raw(session: AsyncSession, raw_data_id: uuid.UUID) -> list[uuid.UUID]:
    rows = await session.execute(
        select(KnowledgeBase.id).where(KnowledgeBase.raw_data_id == raw_data_id)
    )
    return list(rows.scalars().all())


async def delete_by_ids(session: AsyncSession, ids: Sequence[uuid.UUID]) -> None:
    target = list(ids)
    if not target:
        return
    await session.execute(delete(KnowledgeBase).where(KnowledgeBase.id.in_(target)))


__all__ = [
    "SORTABLE",
    "add",
    "add_all",
    "count_by_source",
    "count_by_status",
    "coverage_counts_trgm",
    "coverage_counts_vector",
    "delete_by_ids",
    "delete_faq",
    "delete_seed",
    "existing_questions",
    "get",
    "list_active_snippets",
    "list_for_datasource",
    "list_ids_for_raw",
    "nearest_questions",
    "search",
]
