"""``rag_evaluation_runs`` / ``rag_evaluation_results`` 仓储（Phase 3C）。

只负责 SQL；状态机、重试选择、聚合与执行在 service / runner。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import Select, and_, func, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.pagination import PaginationParams
from app.models import RagCaseReview, RagEvaluationResult, RagEvaluationRun, Task
from app.repositories.pagination import paginate
from app.schemas.base import Pagination

SORTABLE: Mapping[str, InstrumentedAttribute] = {
    "created_at": RagEvaluationRun.created_at,
    "completed_at": RagEvaluationRun.completed_at,
}

RESULT_SORTABLE: Mapping[str, InstrumentedAttribute] = {
    "created_at": RagEvaluationResult.created_at,
    "metric_name": RagEvaluationResult.metric_name,
}


# --------------------------------------------------------------------------- Run


async def add_run(session: AsyncSession, run: RagEvaluationRun) -> RagEvaluationRun:
    session.add(run)
    await session.flush()
    await session.refresh(run)
    return run


async def get_run(session: AsyncSession, run_id: uuid.UUID) -> RagEvaluationRun | None:
    return await session.get(RagEvaluationRun, run_id)


async def get_run_by_task_id(session: AsyncSession, task_id: uuid.UUID) -> RagEvaluationRun | None:
    return await session.scalar(
        select(RagEvaluationRun).where(RagEvaluationRun.task_id == task_id).limit(1)
    )


async def get_run_status(session: AsyncSession, run_id: uuid.UUID) -> tuple[str, str | None] | None:
    """轻量读取 Run 当前状态与 error_message（替代逐条 session.refresh 整行回查）。"""
    row = (
        await session.execute(
            select(RagEvaluationRun.status, RagEvaluationRun.error_message).where(
                RagEvaluationRun.id == run_id
            )
        )
    ).one_or_none()
    if row is None:
        return None
    return str(row[0]), (str(row[1]) if row[1] is not None else None)


async def has_evaluated_retrieval_or_faithfulness(session: AsyncSession, run_id: uuid.UUID) -> bool:
    """轻量 EXISTS 查询判断 Run 是否存在已评分的检索指标或 faithfulness（供 Copilot 边界检测）。"""
    metrics = (
        "hit_rate",
        "mrr",
        "context_recall",
        "context_precision_at_k",
        "context_precision_ap_at_k",
        "faithfulness",
    )
    hit = await session.scalar(
        select(RagEvaluationResult.id)
        .where(
            RagEvaluationResult.run_id == run_id,
            RagEvaluationResult.status == "evaluated",
            RagEvaluationResult.metric_name.in_(metrics),
        )
        .limit(1)
    )
    return hit is not None


async def find_latest_completed_baseline(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    dataset_id: uuid.UUID,
    adapter: str,
    target_id: uuid.UUID | None = None,
    exclude_run_id: uuid.UUID | None = None,
) -> RagEvaluationRun | None:
    """查找同用户、同数据集、同适配器（及目标）最近一次已完成的完整 Run 作为默认基线。"""
    stmt = select(RagEvaluationRun).where(
        RagEvaluationRun.user_id == user_id,
        RagEvaluationRun.dataset_id == dataset_id,
        RagEvaluationRun.adapter == adapter,
        RagEvaluationRun.status == "completed",
        RagEvaluationRun.retry_scope == "all",
        RagEvaluationRun.aggregate.is_not(None),
    )
    if target_id is not None:
        stmt = stmt.where(RagEvaluationRun.target_id == target_id)
    if exclude_run_id is not None:
        stmt = stmt.where(RagEvaluationRun.id != exclude_run_id)
    stmt = stmt.order_by(
        RagEvaluationRun.completed_at.desc(),
        RagEvaluationRun.created_at.desc(),
    ).limit(1)
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_runs(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    dataset_id: uuid.UUID | None = None,
    dataset_version_id: uuid.UUID | None,
    status: str | None,
    execution_mode: str | None,
    adapter: str | None,
    parent_run_id: uuid.UUID | None,
    params: PaginationParams,
) -> tuple[list[RagEvaluationRun], Pagination]:
    stmt: Select = select(RagEvaluationRun)
    if user_id is not None:
        stmt = stmt.where(RagEvaluationRun.user_id == user_id)
    if dataset_id is not None:
        stmt = stmt.where(RagEvaluationRun.dataset_id == dataset_id)
    if dataset_version_id is not None:
        stmt = stmt.where(RagEvaluationRun.dataset_version_id == dataset_version_id)
    if status:
        stmt = stmt.where(RagEvaluationRun.status == status)
    if execution_mode:
        stmt = stmt.where(RagEvaluationRun.execution_mode == execution_mode)
    if adapter:
        stmt = stmt.where(RagEvaluationRun.adapter == adapter)
    if parent_run_id is not None:
        stmt = stmt.where(RagEvaluationRun.parent_run_id == parent_run_id)
    return await paginate(session, stmt, params, sortable=SORTABLE)


async def list_child_runs(
    session: AsyncSession,
    parent_run_id: uuid.UUID,
    *,
    retry_scope: str | None = None,
) -> list[RagEvaluationRun]:
    stmt = select(RagEvaluationRun).where(RagEvaluationRun.parent_run_id == parent_run_id)
    if retry_scope is not None:
        stmt = stmt.where(RagEvaluationRun.retry_scope == retry_scope)
    rows = await session.execute(stmt)
    return list(rows.scalars().all())


async def list_runs_for_trends(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    dataset_id: uuid.UUID,
    dataset_version_id: uuid.UUID | None,
    adapter: str | None,
    include_subset_runs: bool,
    limit: int,
) -> list[RagEvaluationRun]:
    """按数据集查询已完成的评测趋势 Run（默认过滤 badcase_rerun 子集，返回按 created_at 升序）。"""
    stmt = select(RagEvaluationRun).where(
        RagEvaluationRun.dataset_id == dataset_id,
        RagEvaluationRun.aggregate.is_not(None),
        RagEvaluationRun.retry_scope == "all",
    )
    if user_id is not None:
        stmt = stmt.where(RagEvaluationRun.user_id == user_id)
    if dataset_version_id is not None:
        stmt = stmt.where(RagEvaluationRun.dataset_version_id == dataset_version_id)
    if adapter:
        stmt = stmt.where(RagEvaluationRun.adapter == adapter)
    if not include_subset_runs:
        stmt = stmt.where(
            func.coalesce(
                func.jsonb_extract_path_text(RagEvaluationRun.item_selection, "mode"),
                "all",
            )
            == "all"
        )
    stmt = stmt.order_by(RagEvaluationRun.created_at.desc()).limit(limit)
    rows = list((await session.execute(stmt)).scalars().all())
    rows.reverse()
    return rows


async def list_reviews_and_judge_scores_for_calibration(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    dataset_id: uuid.UUID | None,
    since: Any,
) -> tuple[list[RagCaseReview], list[Any]]:
    """查询人工复核记录及对应的主 Judge 指标评分（排除派生指标）。"""
    stmt = (
        select(RagCaseReview)
        .join(RagEvaluationRun, RagCaseReview.run_id == RagEvaluationRun.id)
        .where(func.coalesce(RagCaseReview.reviewed_at, RagCaseReview.updated_at) >= since)
    )
    if user_id is not None:
        stmt = stmt.where(RagEvaluationRun.user_id == user_id)
    if dataset_id is not None:
        stmt = stmt.where(RagEvaluationRun.dataset_id == dataset_id)
    reviews = list((await session.execute(stmt)).scalars().all())
    if not reviews:
        return [], []

    paired_reviews = [row for row in reviews if row.human_score is not None]
    if not paired_reviews:
        return reviews, []

    pairs = list({(row.run_id, row.dataset_item_id) for row in paired_reviews})
    results_stmt = select(
        RagEvaluationResult.run_id,
        RagEvaluationResult.dataset_item_id,
        RagEvaluationResult.metric_name,
        RagEvaluationResult.score,
        RagEvaluationResult.derived_from_result_id,
    ).where(
        and_(
            tuple_(RagEvaluationResult.run_id, RagEvaluationResult.dataset_item_id).in_(pairs),
            RagEvaluationResult.status == "evaluated",
            RagEvaluationResult.score.is_not(None),
            RagEvaluationResult.metric_name.in_(
                ("answer_correctness", "faithfulness", "answer_relevancy")
            ),
            RagEvaluationResult.derived_from_result_id.is_(None),
        )
    )
    results = list((await session.execute(results_stmt)).all())
    return reviews, results


async def list_stale_runs(
    session: AsyncSession, *, heartbeat_before: Any
) -> list[RagEvaluationRun]:
    rows = await session.execute(
        select(RagEvaluationRun)
        .where(
            RagEvaluationRun.status == "running",
            RagEvaluationRun.last_heartbeat_at.is_not(None),
            RagEvaluationRun.last_heartbeat_at < heartbeat_before,
        )
        .order_by(RagEvaluationRun.last_heartbeat_at)
    )
    return list(rows.scalars().all())


async def mark_stale_run_failed(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    cutoff: Any,
    completed_at: Any,
) -> int:
    """原子回收超时 Run；状态已变化时影响 0 行。"""
    result = await session.execute(
        update(RagEvaluationRun)
        .where(
            RagEvaluationRun.id == run_id,
            RagEvaluationRun.status == "running",
            RagEvaluationRun.last_heartbeat_at.is_not(None),
            RagEvaluationRun.last_heartbeat_at < cutoff,
        )
        .values(
            status="failed",
            error_message="stale_worker",
            completed_at=completed_at,
        )
    )
    return int(result.rowcount or 0)


async def mark_stale_task_failed(
    session: AsyncSession,
    *,
    task_id: uuid.UUID,
    completed_at: Any,
) -> int:
    """原子将超时 Run 关联的 Task 标记为 failed。"""
    result = await session.execute(
        update(Task)
        .where(
            Task.id == task_id,
            Task.status.in_(("pending", "running")),
        )
        .values(
            status="failed",
            error_message="worker heartbeat timeout",
            completed_at=completed_at,
        )
    )
    return int(result.rowcount or 0)


async def list_runs_for_summary(
    session: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    dataset_id: uuid.UUID | None = None,
    execution_mode: str | None,
    adapter: str | None,
    limit: int = 1000,
) -> list[RagEvaluationRun]:
    """跨 Run 汇总用：只取已结束且已生成 aggregate 的 Run（最新优先）。"""
    stmt = (
        select(RagEvaluationRun)
        .where(
            RagEvaluationRun.aggregate.is_not(None),
            RagEvaluationRun.parent_run_id.is_(None),
        )
        .order_by(RagEvaluationRun.created_at.desc())
        .limit(limit)
    )
    if user_id is not None:
        stmt = stmt.where(RagEvaluationRun.user_id == user_id)
    if dataset_id is not None:
        stmt = stmt.where(RagEvaluationRun.dataset_id == dataset_id)
    if execution_mode:
        stmt = stmt.where(RagEvaluationRun.execution_mode == execution_mode)
    if adapter:
        stmt = stmt.where(RagEvaluationRun.adapter == adapter)
    rows = await session.execute(stmt)
    return list(rows.scalars().all())


# --------------------------------------------------------------------------- Result


def _result_values(row: RagEvaluationResult) -> dict[str, Any]:
    """批量 INSERT 用的显式列值。

    ``pg_insert`` 会绕过 ORM/服务端默认值，未显式赋值的 NOT NULL 列必须在这里兜底，
    否则会撞 ``null value in column ... violates not-null constraint``。
    """
    return {
        "run_id": row.run_id,
        "dataset_item_id": row.dataset_item_id,
        "trace_id": row.trace_id,
        "metric_name": row.metric_name,
        "metric_version": row.metric_version or "v1",
        "status": row.status,
        "invalid_reason": row.invalid_reason,
        "derived_from_result_id": row.derived_from_result_id,
        "score": row.score,
        "skipped_reason": row.skipped_reason,
        "details": row.details or {},
        "judge_config": row.judge_config or {},
        "raw_output": row.raw_output,
        "raw_truncated": bool(row.raw_truncated),
        "latency_ms": row.latency_ms,
        "error_message": row.error_message,
    }


async def add_results_ignore_conflicts(
    session: AsyncSession, rows: Sequence[RagEvaluationResult]
) -> int:
    """批量写入；同一 (run,item,metric,version) 已存在则跳过（幂等/重投递安全）。"""
    if not rows:
        return 0
    stmt = pg_insert(RagEvaluationResult).values([_result_values(row) for row in rows])
    stmt = stmt.on_conflict_do_nothing(
        index_elements=["run_id", "dataset_item_id", "metric_name", "metric_version"]
    )
    result = await session.execute(stmt)
    return int(result.rowcount or 0)


async def list_results(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    metric_name: str | None,
    status: str | None,
    dataset_item_id: uuid.UUID | None,
    params: PaginationParams,
) -> tuple[list[RagEvaluationResult], Pagination]:
    stmt: Select = select(RagEvaluationResult).where(RagEvaluationResult.run_id == run_id)
    if metric_name:
        stmt = stmt.where(RagEvaluationResult.metric_name == metric_name)
    if status:
        stmt = stmt.where(RagEvaluationResult.status == status)
    if dataset_item_id is not None:
        stmt = stmt.where(RagEvaluationResult.dataset_item_id == dataset_item_id)
    if params.sort is None:
        # P1-2：分页拉全量结果必须稳定排序，否则 LIMIT/OFFSET 可能重复或漏行。
        stmt = stmt.order_by(RagEvaluationResult.dataset_item_id, RagEvaluationResult.metric_name)
    return await paginate(session, stmt, params, sortable=RESULT_SORTABLE)


async def results_for_run(session: AsyncSession, run_id: uuid.UUID) -> list[RagEvaluationResult]:
    rows = await session.execute(
        select(RagEvaluationResult)
        .where(RagEvaluationResult.run_id == run_id)
        .order_by(RagEvaluationResult.dataset_item_id, RagEvaluationResult.metric_name)
    )
    return list(rows.scalars().all())


async def results_for_item(
    session: AsyncSession, *, run_id: uuid.UUID, dataset_item_id: uuid.UUID
) -> list[RagEvaluationResult]:
    rows = await session.execute(
        select(RagEvaluationResult).where(
            RagEvaluationResult.run_id == run_id,
            RagEvaluationResult.dataset_item_id == dataset_item_id,
        )
    )
    return list(rows.scalars().all())


async def get_result_by_key(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    dataset_item_id: uuid.UUID,
    metric_name: str,
    metric_version: str,
) -> RagEvaluationResult | None:
    return await session.scalar(
        select(RagEvaluationResult).where(
            RagEvaluationResult.run_id == run_id,
            RagEvaluationResult.dataset_item_id == dataset_item_id,
            RagEvaluationResult.metric_name == metric_name,
            RagEvaluationResult.metric_version == metric_version,
        )
    )


async def find_owned_run_ids(
    session: AsyncSession, *, run_ids: Sequence[uuid.UUID], user_id: uuid.UUID
) -> set[uuid.UUID]:
    ids = list(run_ids)
    if not ids:
        return set()
    rows = await session.execute(
        select(RagEvaluationRun.id).where(
            RagEvaluationRun.id.in_(ids),
            RagEvaluationRun.user_id == user_id,
        )
    )
    return set(rows.scalars().all())


# --------------------------------------------------------------------------- Case 人工复核


async def list_case_reviews(session: AsyncSession, run_id: uuid.UUID) -> list[RagCaseReview]:
    rows = await session.execute(
        select(RagCaseReview)
        .where(RagCaseReview.run_id == run_id)
        .order_by(RagCaseReview.updated_at.desc())
        .execution_options(populate_existing=True)
    )
    return list(rows.scalars().all())


async def get_case_review(
    session: AsyncSession, *, run_id: uuid.UUID, dataset_item_id: uuid.UUID
) -> RagCaseReview | None:
    return await session.scalar(
        select(RagCaseReview)
        .where(
            RagCaseReview.run_id == run_id,
            RagCaseReview.dataset_item_id == dataset_item_id,
        )
        .execution_options(populate_existing=True)
    )


async def upsert_case_review(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    dataset_item_id: uuid.UUID,
    verdict: str,
    root_cause: str | None,
    symptom_tag: str | None = None,
    human_score: float | None,
    note: str | None,
    reviewed_by: uuid.UUID,
    reviewed_at: Any,
    promoted_gap_id: uuid.UUID | None = None,
) -> RagCaseReview:
    """幂等写入或更新单条 Case 人工复核记录。"""
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "run_id": run_id,
        "dataset_item_id": dataset_item_id,
        "verdict": verdict,
        "root_cause": root_cause,
        "symptom_tag": symptom_tag,
        "human_score": human_score,
        "note": note,
        "reviewed_by": reviewed_by,
        "reviewed_at": reviewed_at,
        "created_at": reviewed_at,
        "updated_at": reviewed_at,
    }
    if promoted_gap_id is not None:
        values["promoted_gap_id"] = promoted_gap_id
    set_fields: dict[str, Any] = {
        "verdict": verdict,
        "root_cause": root_cause,
        "symptom_tag": symptom_tag,
        "human_score": human_score,
        "note": note,
        "reviewed_by": reviewed_by,
        "reviewed_at": reviewed_at,
        "updated_at": reviewed_at,
    }
    if promoted_gap_id is not None:
        set_fields["promoted_gap_id"] = promoted_gap_id

    stmt = (
        pg_insert(RagCaseReview.__table__)  # type: ignore[arg-type]
        .values(values)
        .on_conflict_do_update(
            index_elements=["run_id", "dataset_item_id"],
            set_=set_fields,
        )
    )
    await session.execute(stmt)
    await session.flush()
    review = await get_case_review(session, run_id=run_id, dataset_item_id=dataset_item_id)
    assert review is not None
    return review


__all__ = [
    "RESULT_SORTABLE",
    "SORTABLE",
    "add_results_ignore_conflicts",
    "add_run",
    "find_owned_run_ids",
    "get_case_review",
    "get_result_by_key",
    "get_run",
    "get_run_by_task_id",
    "get_run_status",
    "has_evaluated_retrieval_or_faithfulness",
    "list_case_reviews",
    "list_child_runs",
    "list_results",
    "list_reviews_and_judge_scores_for_calibration",
    "list_runs",
    "list_runs_for_summary",
    "list_runs_for_trends",
    "list_stale_runs",
    "mark_stale_run_failed",
    "mark_stale_task_failed",
    "results_for_item",
    "results_for_run",
    "upsert_case_review",
]
