"""``cleaned_data`` 仓储：对话清洗结果的读写。"""
from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Select, and_, any_, case, func, literal, not_, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.pagination import PaginationParams
from app.repositories.pagination import paginate
from app.models import CleanedData, RawData
from app.schemas.base import Pagination

#: 允许排序的字段白名单（不在白名单内的 sort 会被忽略）
SORTABLE: Mapping[str, InstrumentedAttribute] = {
    "timestamp": CleanedData.timestamp,
    "quality_score": CleanedData.quality_score,
    "created_at": CleanedData.created_at,
}


def _source_category_rank() -> Any:
    """来源顺序优先级：1=对话顺序，2=录音转写顺序，3=文本顺序。"""
    raw_fmt = RawData.raw_content["format"].astext
    meta_source = CleanedData.metadata_["source"].astext
    return case(
        (
            or_(
                raw_fmt.in_(("csv", "json", "xlsx", "xls")),
                meta_source == "rule_parser",
            ),
            1,
        ),
        (
            or_(
                raw_fmt == "media",
                meta_source.in_(("asr", "asr_structured")),
            ),
            2,
        ),
        else_=3,
    )


def _source_order_clauses(*, descending: bool = False) -> tuple[Any, ...]:
    """返回默认来源顺序排序表达式：来源类型 → 文件时间/ID → source_order → 时间 → 创建时间。"""
    rank = _source_category_rank()
    if descending:
        return (
            rank.desc(),
            RawData.created_at.desc().nullslast(),
            CleanedData.raw_data_id.desc(),
            CleanedData.source_order.desc().nullslast(),
            CleanedData.timestamp.desc().nullslast(),
            CleanedData.created_at.desc().nullslast(),
        )
    return (
        rank.asc(),
        RawData.created_at.asc().nullslast(),
        CleanedData.raw_data_id.asc(),
        CleanedData.source_order.asc().nullslast(),
        CleanedData.timestamp.asc().nullslast(),
        CleanedData.created_at.asc().nullslast(),
    )


#: 三区分流阈值：绿区 >= 85 且无问题；红区 < 40 或消息为空；其余为灰区
TRIAGE_GREEN_MIN_SCORE = 85.0
TRIAGE_RED_MAX_SCORE = 40.0


def _triage_predicates() -> tuple[Any, Any, Any]:
    """返回互斥且完备的 ``(green_expr, gray_expr, red_expr)`` SQL 条件。"""
    no_issues = or_(
        CleanedData.issues.is_(None),
        func.cardinality(CleanedData.issues) == 0,
    )
    red_expr = or_(
        and_(
            CleanedData.quality_score.is_not(None), CleanedData.quality_score < TRIAGE_RED_MAX_SCORE
        ),
        func.trim(CleanedData.user_message) == "",
        func.trim(CleanedData.ai_response) == "",
    )
    green_expr = and_(
        not_(red_expr),
        CleanedData.quality_score.is_not(None),
        CleanedData.quality_score >= TRIAGE_GREEN_MIN_SCORE,
        no_issues,
    )
    gray_expr = and_(not_(red_expr), not_(green_expr))
    return green_expr, gray_expr, red_expr


def _filter_conditions(
    *,
    datasource_id: uuid.UUID,
    quality_score_min: float | None = None,
    quality_score_max: float | None = None,
    has_issues: bool | None = None,
    issue: str | None = None,
    search: str | None = None,
    triage_zone: str | None = None,
    review_status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> list[Any]:
    conditions: list[Any] = [CleanedData.datasource_id == datasource_id]
    if quality_score_min is not None:
        conditions.append(CleanedData.quality_score >= quality_score_min)
    if quality_score_max is not None:
        conditions.append(CleanedData.quality_score <= quality_score_max)
    if has_issues is True:
        conditions.append(func.cardinality(CleanedData.issues) > 0)
    elif has_issues is False:
        conditions.append(
            or_(CleanedData.issues.is_(None), func.cardinality(CleanedData.issues) == 0)
        )
    if issue:
        conditions.append(literal(issue) == any_(CleanedData.issues))
    if search and search.strip():
        escaped = search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        conditions.append(
            or_(
                CleanedData.user_message.ilike(pattern, escape="\\"),
                CleanedData.ai_response.ilike(pattern, escape="\\"),
            )
        )
    if triage_zone in ("green", "gray", "red"):
        green_expr, gray_expr, red_expr = _triage_predicates()
        zone_map = {"green": green_expr, "gray": gray_expr, "red": red_expr}
        conditions.append(zone_map[triage_zone])
    if review_status:
        conditions.append(CleanedData.review_status == review_status)
    if date_from is not None:
        conditions.append(CleanedData.timestamp >= date_from)
    if date_to is not None:
        conditions.append(CleanedData.timestamp <= date_to)
    return conditions


def _filtered(
    stmt: Select,
    *,
    datasource_id: uuid.UUID,
    quality_score_min: float | None = None,
    quality_score_max: float | None = None,
    has_issues: bool | None = None,
    issue: str | None = None,
    search: str | None = None,
    triage_zone: str | None = None,
    review_status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> Select:
    return stmt.where(
        *_filter_conditions(
            datasource_id=datasource_id,
            quality_score_min=quality_score_min,
            quality_score_max=quality_score_max,
            has_issues=has_issues,
            issue=issue,
            search=search,
            triage_zone=triage_zone,
            review_status=review_status,
            date_from=date_from,
            date_to=date_to,
        )
    )


async def list_for_datasource(
    session: AsyncSession,
    datasource_id: uuid.UUID,
    *,
    params: PaginationParams,
    quality_score_min: float | None = None,
    quality_score_max: float | None = None,
    has_issues: bool | None = None,
    issue: str | None = None,
    search: str | None = None,
    triage_zone: str | None = None,
    review_status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> tuple[list[CleanedData], Pagination]:
    """数据源下的对话列表（带三区分流 / 质量分 / 问题 / 关键词 / 审核状态 / 时间范围过滤）。"""
    stmt = _filtered(
        select(CleanedData).outerjoin(RawData, CleanedData.raw_data_id == RawData.id),
        datasource_id=datasource_id,
        quality_score_min=quality_score_min,
        quality_score_max=quality_score_max,
        has_issues=has_issues,
        issue=issue,
        search=search,
        triage_zone=triage_zone,
        review_status=review_status,
        date_from=date_from,
        date_to=date_to,
    )
    if params.sort is None or params.sort in ("source_order", "-source_order"):
        stmt = stmt.order_by(*_source_order_clauses(descending=(params.sort == "-source_order")))
        return await paginate(
            session,
            stmt,
            PaginationParams(page=params.page, limit=params.limit, sort=None),
            sortable=None,
        )
    return await paginate(session, stmt, params, sortable=SORTABLE)


async def list_for_export(
    session: AsyncSession,
    datasource_id: uuid.UUID,
    *,
    quality_score_min: float | None = None,
    quality_score_max: float | None = None,
    has_issues: bool | None = None,
    issue: str | None = None,
    search: str | None = None,
    triage_zone: str | None = None,
    review_status: str | None = None,
    limit: int = 2000,
) -> tuple[list[CleanedData], int]:
    """按筛选条件读取待导出的清洗记录及匹配总数（按质量分降序、创建时间降序）。"""
    conditions = _filter_conditions(
        datasource_id=datasource_id,
        quality_score_min=quality_score_min,
        quality_score_max=quality_score_max,
        has_issues=has_issues,
        issue=issue,
        search=search,
        triage_zone=triage_zone,
        review_status=review_status,
    )
    total = int(
        (await session.execute(select(func.count(CleanedData.id)).where(*conditions))).scalar_one()
    )
    if limit <= 0 or total == 0:
        return [], total
    rows = (
        (
            await session.execute(
                select(CleanedData)
                .where(*conditions)
                .order_by(
                    CleanedData.quality_score.desc().nullslast(), CleanedData.created_at.desc()
                )
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return list(rows), total


async def get(session: AsyncSession, data_id: uuid.UUID) -> CleanedData | None:
    return await session.get(CleanedData, data_id)


async def get_by_ids(
    session: AsyncSession, data_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, CleanedData]:
    """按 ID 批量加载清洗对话，避免列表序列化时 N+1 查询。"""
    unique_ids = list(dict.fromkeys(data_ids))
    if not unique_ids:
        return {}
    rows = (
        (await session.execute(select(CleanedData).where(CleanedData.id.in_(unique_ids))))
        .scalars()
        .all()
    )
    return {row.id: row for row in rows}


async def list_for_analysis(
    session: AsyncSession,
    datasource_id: uuid.UUID,
    *,
    limit: int,
    newest_first: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> list[CleanedData]:
    """取一段对话用于 AI 分析（洞察 / 知识提取）。

    ``newest_first=True`` 时按创建时间倒序（知识提取看最近的对话），
    否则按时间戳正序（洞察按时间线讲）。
    """
    stmt = select(CleanedData).where(
        CleanedData.datasource_id == datasource_id,
        CleanedData.review_status != "discarded",
    )
    if date_from is not None:
        stmt = stmt.where(CleanedData.timestamp >= date_from)
    if date_to is not None:
        stmt = stmt.where(CleanedData.timestamp <= date_to)
    if newest_first:
        stmt = stmt.order_by(CleanedData.created_at.desc())
    else:
        stmt = stmt.order_by(CleanedData.timestamp.asc())
    return list((await session.execute(stmt.limit(limit))).scalars().all())


async def load_evaluable(
    session: AsyncSession,
    *,
    datasource_id: uuid.UUID,
    data_ids: Sequence[uuid.UUID] | None = None,
    limit: int,
) -> tuple[int, list[CleanedData]]:
    """加载可评估对话：``ai_response`` 非空（单声道转写记录没有客服回复）。

    返回 ``(总数, 本次要评估的批次)``；总数用于进度展示。
    """
    filters: list[Any] = [
        CleanedData.datasource_id == datasource_id,
        CleanedData.review_status != "discarded",
    ]
    if data_ids:
        filters.append(CleanedData.id.in_(data_ids))

    total = int(
        await session.scalar(select(func.count()).select_from(CleanedData).where(*filters)) or 0
    )
    stmt = (
        select(CleanedData)
        .where(*filters, func.trim(CleanedData.ai_response) != "")
        .order_by(CleanedData.created_at.asc())
        .limit(limit)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    return total, rows


async def count_for_datasource(session: AsyncSession, datasource_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(CleanedData)
            .where(CleanedData.datasource_id == datasource_id)
        )
        or 0
    )


async def insert_ignore_conflicts(
    session: AsyncSession, rows: Iterable[Mapping[str, Any]]
) -> list[tuple[uuid.UUID, float | None]]:
    """批量写入，命中唯一索引 ``(raw_data_id, dialogue_id)`` 的行直接跳过。

    返回真正插入的 ``(id, quality_score)``，调用方据此统计新增与均分。
    """
    payload = list(rows)
    if not payload:
        return []
    stmt = (
        # 用 Table 而非 ORM 实体做批量 upsert（避免 ORM 批量语义）；
        # mypy 把 __table__ 推断成 FromClause，这里显式忽略参数类型
        pg_insert(CleanedData.__table__)  # type: ignore[arg-type]
        .values(payload)
        .on_conflict_do_nothing(index_elements=["raw_data_id", "dialogue_id"])
        .returning(CleanedData.__table__.c.id, CleanedData.__table__.c.quality_score)
    )
    inserted = (await session.execute(stmt)).all()
    return [(row.id, row.quality_score) for row in inserted]


async def delete_for_raw(session: AsyncSession, raw_data_id: uuid.UUID) -> int:
    """删除某个原始文件派生的全部对话（切分重跑时用于「整体替换」）。"""
    from sqlalchemy import delete

    result = await session.execute(
        delete(CleanedData).where(CleanedData.raw_data_id == raw_data_id)
    )
    return int(result.rowcount or 0)


async def stats_for_datasource(
    session: AsyncSession, datasource_id: uuid.UUID
) -> tuple[int, float]:
    """数据源下有效清洗对话的总条数与平均质量分（排除已丢弃记录）。"""
    row = (
        await session.execute(
            select(
                func.count().label("total"),
                func.avg(CleanedData.quality_score).label("avg_score"),
            ).where(
                CleanedData.datasource_id == datasource_id,
                CleanedData.review_status != "discarded",
            )
        )
    ).one()
    return int(row.total or 0), float(row.avg_score or 0)


async def batch_update_review(
    session: AsyncSession,
    *,
    datasource_id: uuid.UUID,
    ids: Sequence[uuid.UUID],
    review_status: str,
    reviewed_by: uuid.UUID,
    reviewed_at: datetime,
    review_note: str | None = None,
) -> int:
    """批量更新清洗记录的人工审核状态，返回受影响行数。"""
    unique_ids = list(dict.fromkeys(ids))
    if not unique_ids:
        return 0
    values: dict[str, Any] = {
        "review_status": review_status,
        "reviewed_by": reviewed_by,
        "reviewed_at": reviewed_at,
    }
    if review_note is not None:
        values["review_note"] = review_note
    stmt = (
        update(CleanedData)
        .where(
            CleanedData.datasource_id == datasource_id,
            CleanedData.id.in_(unique_ids),
        )
        .values(**values)
    )
    result = await session.execute(stmt)
    return int(result.rowcount or 0)


async def batch_update_review_by_filter(
    session: AsyncSession,
    *,
    datasource_id: uuid.UUID,
    review_status: str,
    reviewed_by: uuid.UUID,
    reviewed_at: datetime,
    review_note: str | None = None,
    quality_score_min: float | None = None,
    quality_score_max: float | None = None,
    has_issues: bool | None = None,
    issue: str | None = None,
    search: str | None = None,
    triage_zone: str | None = None,
    current_review_status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> int:
    """按筛选条件一次性批量更新审核状态（支持跨页数千条记录快速处理）。"""
    conditions = _filter_conditions(
        datasource_id=datasource_id,
        quality_score_min=quality_score_min,
        quality_score_max=quality_score_max,
        has_issues=has_issues,
        issue=issue,
        search=search,
        triage_zone=triage_zone,
        review_status=current_review_status,
        date_from=date_from,
        date_to=date_to,
    )
    values: dict[str, Any] = {
        "review_status": review_status,
        "reviewed_by": reviewed_by,
        "reviewed_at": reviewed_at,
    }
    if review_note is not None:
        values["review_note"] = review_note
    stmt = update(CleanedData).where(*conditions).values(**values)
    result = await session.execute(stmt)
    return int(result.rowcount or 0)


async def review_summary_for_datasource(
    session: AsyncSession, datasource_id: uuid.UUID
) -> dict[str, Any]:
    """单条 SQL 聚合返回审核进度与三区分流统计（绿区/灰区/红区总量与待审量）。"""
    green_expr, gray_expr, red_expr = _triage_predicates()
    is_pending = CleanedData.review_status == "pending"
    row = (
        await session.execute(
            select(
                func.count().label("total"),
                func.count().filter(is_pending).label("pending"),
                func.count().filter(CleanedData.review_status == "approved").label("approved"),
                func.count().filter(CleanedData.review_status == "discarded").label("discarded"),
                func.count().filter(green_expr).label("green"),
                func.count().filter(gray_expr).label("gray"),
                func.count().filter(red_expr).label("red"),
                func.count().filter(and_(green_expr, is_pending)).label("green_pending"),
                func.count().filter(and_(gray_expr, is_pending)).label("gray_pending"),
                func.count().filter(and_(red_expr, is_pending)).label("red_pending"),
            ).where(CleanedData.datasource_id == datasource_id)
        )
    ).one()
    return {
        "total": int(row.total or 0),
        "pending": int(row.pending or 0),
        "approved": int(row.approved or 0),
        "discarded": int(row.discarded or 0),
        "triage": {
            "green": int(row.green or 0),
            "gray": int(row.gray or 0),
            "red": int(row.red or 0),
        },
        "triage_pending": {
            "green": int(row.green_pending or 0),
            "gray": int(row.gray_pending or 0),
            "red": int(row.red_pending or 0),
        },
    }


async def score_buckets_for_datasource(
    session: AsyncSession, datasource_id: uuid.UUID
) -> dict[str, int]:
    """统计有效清洗记录的质量分分布桶（<60 / 60-79 / 80+ / unscored）。"""
    active = and_(
        CleanedData.datasource_id == datasource_id,
        CleanedData.review_status != "discarded",
    )
    row = (
        await session.execute(
            select(
                func.count().filter(CleanedData.quality_score < 60).label("lt_60"),
                func.count()
                .filter(and_(CleanedData.quality_score >= 60, CleanedData.quality_score < 80))
                .label("mid_60_79"),
                func.count().filter(CleanedData.quality_score >= 80).label("gte_80"),
                func.count().filter(CleanedData.quality_score.is_(None)).label("unscored"),
            ).where(active)
        )
    ).one()
    return {
        "lt_60": int(row.lt_60 or 0),
        "mid_60_79": int(row.mid_60_79 or 0),
        "gte_80": int(row.gte_80 or 0),
        "unscored": int(row.unscored or 0),
    }


async def issue_breakdown_for_datasource(
    session: AsyncSession, datasource_id: uuid.UUID
) -> dict[str, int]:
    """按问题标签统计出现次数（排除已丢弃记录）。"""
    issue_col = func.unnest(CleanedData.issues).label("issue")
    subq = (
        select(issue_col)
        .where(
            CleanedData.datasource_id == datasource_id,
            CleanedData.review_status != "discarded",
            CleanedData.issues.is_not(None),
        )
        .subquery()
    )
    rows = (
        await session.execute(
            select(subq.c.issue, func.count().label("cnt"))
            .group_by(subq.c.issue)
            .order_by(func.count().desc())
        )
    ).all()
    return {str(r.issue): int(r.cnt or 0) for r in rows if r.issue}


__all__ = [
    "SORTABLE",
    "TRIAGE_GREEN_MIN_SCORE",
    "TRIAGE_RED_MAX_SCORE",
    "batch_update_review",
    "batch_update_review_by_filter",
    "count_for_datasource",
    "delete_for_raw",
    "get",
    "get_by_ids",
    "insert_ignore_conflicts",
    "issue_breakdown_for_datasource",
    "list_for_analysis",
    "list_for_datasource",
    "load_evaluable",
    "review_summary_for_datasource",
    "score_buckets_for_datasource",
    "stats_for_datasource",
]
