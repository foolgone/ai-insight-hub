"""``analysis_results`` 仓储：质量评估 / 洞察 / 摘要等分析结果的写入与读取。"""
from __future__ import annotations

import uuid

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import Float, Select, case, cast, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.pagination import PaginationParams
from app.models import AnalysisResult
from app.repositories.pagination import paginate
from app.schemas.base import Pagination

QUALITY_SORTABLE: Mapping[str, InstrumentedAttribute] = {
    "created_at": AnalysisResult.created_at,
}
QUALITY_DIMENSIONS: tuple[str, ...] = (
    "accuracy",
    "completeness",
    "hallucination",
    "tone",
    "compliance",
)


def _base(datasource_id: uuid.UUID, analysis_type: str | None = None) -> Select:
    stmt = select(AnalysisResult).where(AnalysisResult.datasource_id == datasource_id)
    if analysis_type is not None:
        stmt = stmt.where(AnalysisResult.analysis_type == analysis_type)
    return stmt


async def add(session: AsyncSession, result: AnalysisResult) -> AnalysisResult:
    """写入一条分析结果（由调用方负责 flush/commit）。"""
    session.add(result)
    return result


async def list_by_type(
    session: AsyncSession,
    datasource_id: uuid.UUID,
    analysis_type: str,
    *,
    limit: int = 100,
) -> list[AnalysisResult]:
    stmt = (
        _base(datasource_id, analysis_type).order_by(AnalysisResult.created_at.desc()).limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_for_task(
    session: AsyncSession,
    task_id: uuid.UUID,
    *,
    analysis_type: str | None = None,
) -> list[AnalysisResult]:
    """取某个批次（任务）产生的全部结果，按对话顺序返回，供批次对比使用。"""
    stmt = select(AnalysisResult).where(AnalysisResult.task_id == task_id)
    if analysis_type is not None:
        stmt = stmt.where(AnalysisResult.analysis_type == analysis_type)
    stmt = stmt.order_by(AnalysisResult.data_id)
    return list((await session.execute(stmt)).scalars().all())


async def aggregate_by_task(
    session: AsyncSession,
    task_ids: list[uuid.UUID],
    analysis_type: str = "quality",
) -> dict[uuid.UUID, tuple[int, float]]:
    """按批次聚合 ``(样本数, 平均总分)``；没有结果的批次不出现在返回值里。"""
    if not task_ids:
        return {}
    overall = cast(AnalysisResult.result["overall_score"].astext, Float)
    rows = (
        await session.execute(
            select(
                AnalysisResult.task_id,
                func.count().label("total"),
                func.coalesce(func.avg(overall), 0).label("avg_score"),
            )
            .where(
                AnalysisResult.task_id.in_(task_ids),
                AnalysisResult.analysis_type == analysis_type,
            )
            .group_by(AnalysisResult.task_id)
        )
    ).all()
    return {
        row.task_id: (int(row.total or 0), float(row.avg_score or 0))
        for row in rows
        if row.task_id is not None
    }


async def list_quality_paginated(
    session: AsyncSession,
    datasource_id: uuid.UUID,
    *,
    params: PaginationParams,
) -> tuple[list[AnalysisResult], Pagination]:
    stmt = _base(datasource_id, "quality")
    return await paginate(session, stmt, params, sortable=QUALITY_SORTABLE)


async def quality_summary(session: AsyncSession, datasource_id: uuid.UUID) -> dict[str, Any]:
    """数据源下质量评估的聚合统计（总条数、均分、需复核数、5 维度均分）。"""
    overall = cast(AnalysisResult.result["overall_score"].astext, Float)
    row = (
        await session.execute(
            select(
                func.count().label("total"),
                func.coalesce(func.avg(overall), 0).label("avg_score"),
                func.coalesce(
                    func.sum(
                        case(
                            (AnalysisResult.result["needs_review"].astext == "true", 1),
                            else_=0,
                        )
                    ),
                    0,
                ).label("needs_review"),
                *[
                    func.coalesce(
                        func.avg(
                            cast(
                                AnalysisResult.result["dimensions"][dimension]["score"].astext,
                                Float,
                            )
                        ),
                        0,
                    ).label(f"avg_{dimension}")
                    for dimension in QUALITY_DIMENSIONS
                ],
            ).where(
                AnalysisResult.datasource_id == datasource_id,
                AnalysisResult.analysis_type == "quality",
            )
        )
    ).one()
    return {
        "total": int(row.total or 0),
        "avg_overall_score": round(float(row.avg_score or 0), 2),
        "needs_review_count": int(row.needs_review or 0),
        "dimension_averages": {
            dimension: round(float(getattr(row, f"avg_{dimension}") or 0), 2)
            for dimension in QUALITY_DIMENSIONS
        },
    }


async def list_transcript_summaries(
    session: AsyncSession,
    datasource_id: uuid.UUID,
    *,
    limit: int = 20,
) -> list[AnalysisResult]:
    stmt = (
        select(AnalysisResult)
        .where(
            AnalysisResult.datasource_id == datasource_id,
            AnalysisResult.analysis_type == "other",
            AnalysisResult.result["kind"].astext == "transcript_summary",
        )
        .order_by(AnalysisResult.created_at.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())


async def count_by_type(session: AsyncSession, datasource_id: uuid.UUID, analysis_type: str) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(AnalysisResult)
            .where(
                AnalysisResult.datasource_id == datasource_id,
                AnalysisResult.analysis_type == analysis_type,
            )
        )
        or 0
    )


async def get_latest_by_type(
    session: AsyncSession, datasource_id: uuid.UUID, analysis_type: str
) -> AnalysisResult | None:
    return await session.scalar(
        _base(datasource_id, analysis_type).order_by(AnalysisResult.created_at.desc()).limit(1)
    )


async def list_ids_for_raw(
    session: AsyncSession, raw_data_id: uuid.UUID, *, analysis_type: str
) -> list[uuid.UUID]:
    rows = await session.execute(
        select(AnalysisResult.id).where(
            AnalysisResult.raw_data_id == raw_data_id,
            AnalysisResult.analysis_type == analysis_type,
        )
    )
    return list(rows.scalars().all())


async def delete_by_ids(session: AsyncSession, ids: Sequence[uuid.UUID]) -> None:
    target = list(ids)
    if not target:
        return
    await session.execute(delete(AnalysisResult).where(AnalysisResult.id.in_(target)))


__all__ = [
    "QUALITY_DIMENSIONS",
    "QUALITY_SORTABLE",
    "add",
    "aggregate_by_task",
    "count_by_type",
    "delete_by_ids",
    "get_latest_by_type",
    "list_by_type",
    "list_for_task",
    "list_ids_for_raw",
    "list_quality_paginated",
    "list_transcript_summaries",
    "quality_summary",
]
