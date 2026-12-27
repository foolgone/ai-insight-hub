"""RAG 批量评测 API（Phase 3C）。

- 创建/重试：落库后入队（先 commit，避免 worker 读不到）；
- 查询：Run 与 Task 状态分别返回，不混为一谈；
- 失败样本与结果列表支持 metric/status 过滤。
"""
from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, Query, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    pagination_params,
    require_llm_credential,
    require_roles,
    require_scopes,
)
from app.application.blackbox_rules import (
    render_remediation_csv,
    render_remediation_markdown,
)
from app.composition import enqueue
from app.core.database import get_db
from app.core.pagination import PaginationParams
from app.models import RagEvaluationRun, Task, User
from app.schemas.base import Page
from app.schemas.rag_evaluation import (
    CalibrationMetricName,
    EvaluationSummaryGroup,
    RagBadcaseRerunRequest,
    RagByoImportRequest,
    RagByoImportResponse,
    RagCalibrationResponse,
    RagCalibrationScoreAlignment,
    RagCaseReviewListResponse,
    RagCaseReviewRead,
    RagCaseReviewSummary,
    RagCaseReviewUpsert,
    RagCompareResponse,
    RagEvaluationCreate,
    RagEvaluationCreated,
    RagEvaluationResultRead,
    RagEvaluationRunListItem,
    RagEvaluationRunRead,
    RagEvaluationSummary,
    RagEvaluationTrendPoint,
    RagEvaluationTrendsResponse,
    RagGateCreatedResponse,
    RagGateCreateRequest,
    RagGateReportResponse,
    RagPlaygroundRequest,
    RagPlaygroundResponse,
    RagPromoteGapRequest,
    RagPromoteGapResponse,
    RagRemediationPlanResponse,
)
from app.services import rag_evaluation_service as service
from app.services import rag_playground_service
from app.services import task_service

router = APIRouter()

READ_ROLES = ("admin", "user", "viewer")
WRITE_ROLES = ("admin", "user")


async def _tasks_by_id(
    session: AsyncSession, runs: list[RagEvaluationRun]
) -> dict[uuid.UUID, Task]:
    ids = [run.task_id for run in runs if run.task_id is not None]
    return await task_service.get_by_ids(session, ids)


def _run_read(run: RagEvaluationRun, task: Task | None) -> RagEvaluationRunRead:
    return RagEvaluationRunRead(
        id=run.id,
        task_id=run.task_id,
        task_status=task.status if task else None,
        task_progress=task.progress if task else None,
        parent_run_id=run.parent_run_id,
        attempt=run.attempt,
        retry_scope=run.retry_scope,
        dataset_id=run.dataset_id,
        dataset_name=run.dataset_name,
        dataset_version_id=run.dataset_version_id,
        dataset_checksum=run.dataset_checksum,
        execution_mode=run.execution_mode,
        adapter=run.adapter,
        target_id=run.target_id,
        retrieval_config=dict(run.retrieval_config or {}),
        judge_config=dict(run.judge_config or {}),
        config_snapshot=dict(run.config_snapshot or {}),
        item_selection=dict(run.item_selection or {}),
        total_items=run.total_items,
        completed_items=run.completed_items,
        skipped_items=run.skipped_items,
        failed_items=run.failed_items,
        evaluated_items=run.evaluated_items,
        invalid_items=run.invalid_items,
        unprocessed_items=run.unprocessed_items,
        status=run.status,
        aggregate=run.aggregate,
        error_message=run.error_message,
        started_at=run.started_at,
        completed_at=run.completed_at,
        created_at=run.created_at,
    )


def _run_list_item(run: RagEvaluationRun, task: Task | None) -> RagEvaluationRunListItem:
    return RagEvaluationRunListItem(
        id=run.id,
        task_id=run.task_id,
        task_status=task.status if task else None,
        parent_run_id=run.parent_run_id,
        attempt=run.attempt,
        dataset_name=run.dataset_name,
        dataset_version_id=run.dataset_version_id,
        execution_mode=run.execution_mode,
        adapter=run.adapter,
        target_id=run.target_id,
        selection_mode=str((run.item_selection or {}).get("mode") or "all"),
        total_items=run.total_items,
        completed_items=run.completed_items,
        skipped_items=run.skipped_items,
        failed_items=run.failed_items,
        evaluated_items=run.evaluated_items,
        invalid_items=run.invalid_items,
        unprocessed_items=run.unprocessed_items,
        status=run.status,
        aggregate=run.aggregate,
        error_message=run.error_message,
        created_at=run.created_at,
        completed_at=run.completed_at,
    )


def _result_read(row) -> RagEvaluationResultRead:  # noqa: ANN001 - ORM 行
    return RagEvaluationResultRead(
        id=row.id,
        run_id=row.run_id,
        dataset_item_id=row.dataset_item_id,
        trace_id=row.trace_id,
        metric_name=row.metric_name,
        metric_version=row.metric_version,
        status=row.status,
        invalid_reason=row.invalid_reason,
        derived_from_result_id=row.derived_from_result_id,
        score=row.score,
        skipped_reason=row.skipped_reason,
        details=dict(row.details or {}),
        judge_config=dict(row.judge_config or {}),
        raw_output=row.raw_output,
        raw_truncated=row.raw_truncated,
        latency_ms=row.latency_ms,
        error_message=row.error_message,
        created_at=row.created_at,
    )


@router.post(
    "",
    response_model=RagEvaluationCreated,
    response_model_by_alias=False,
    status_code=status.HTTP_202_ACCEPTED,
    summary="创建批量评测（202）",
)
async def create_evaluation(
    payload: RagEvaluationCreate,
    user: User = Depends(require_scopes("rag:eval", roles=WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagEvaluationCreated:
    # P1-7：仅当启用 LLM Judge 或知识库 LLM 合成时执行 BYOK 凭据守门；纯确定性断言模式 0 LLM 依赖
    if service.needs_llm_credential(
        execution_mode=payload.execution_mode,
        judge_metrics=payload.judge_metrics,
        adapter=payload.adapter,
        synthesis_mode=payload.synthesis_mode,
    ):
        await require_llm_credential(user=user, session=session)
    run, task = await service.create_run(session, user=user, payload=payload)
    await enqueue.commit_and_dispatch(
        session,
        task,
        enqueue.enqueue_rag_evaluation,
        dispatch_id=str(run.id),
        extra_targets=(run,),
    )
    return RagEvaluationCreated(run_id=run.id, task_id=task.id, status=run.status)


@router.post(
    "/gate",
    response_model=RagGateCreatedResponse,
    response_model_by_alias=False,
    status_code=status.HTTP_202_ACCEPTED,
    summary="触发 CI/CD 回归门禁评测（202，自动解析基线并落 gate_policy 快照）",
)
async def create_gate_evaluation(
    payload: RagGateCreateRequest,
    user: User = Depends(require_scopes("rag:eval", roles=WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagGateCreatedResponse:
    if service.needs_llm_credential(
        execution_mode=payload.execution_mode,
        judge_metrics=payload.judge_metrics,
        adapter=payload.adapter,
        synthesis_mode=payload.synthesis_mode,
    ):
        await require_llm_credential(user=user, session=session)
    run, task, baseline_id = await service.create_gate_run(session, user=user, payload=payload)
    await enqueue.commit_and_dispatch(
        session,
        task,
        enqueue.enqueue_rag_evaluation,
        dispatch_id=str(run.id),
        extra_targets=(run,),
    )
    return RagGateCreatedResponse(
        run_id=run.id,
        task_id=task.id,
        status=run.status,
        baseline_run_id=baseline_id,
    )


@router.get(
    "",
    response_model=Page[RagEvaluationRunListItem],
    response_model_by_alias=False,
    summary="评测 Run 列表",
)
async def list_evaluations(
    dataset_id: uuid.UUID | None = Query(default=None),
    dataset_version_id: uuid.UUID | None = Query(default=None),
    run_status: str | None = Query(default=None, alias="status", max_length=20),
    execution_mode: str | None = Query(default=None, max_length=20),
    adapter: str | None = Query(default=None, max_length=50),
    params: PaginationParams = Depends(pagination_params),
    user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> Page[RagEvaluationRunListItem]:
    runs, pagination = await service.list_runs(
        session,
        user=user,
        dataset_id=dataset_id,
        dataset_version_id=dataset_version_id,
        status=run_status,
        execution_mode=execution_mode,
        adapter=adapter,
        params=params,
    )
    tasks = await _tasks_by_id(session, runs)
    return Page[RagEvaluationRunListItem](
        items=[
            _run_list_item(run, tasks.get(run.task_id) if run.task_id else None) for run in runs
        ],
        pagination=pagination,
    )


@router.get(
    "/summary",
    response_model=RagEvaluationSummary,
    response_model_by_alias=False,
    summary="跨 Run 分组汇总（doc/conv、mode、adapter、metric_version 分组）",
)
async def evaluation_summary(
    dataset_id: uuid.UUID | None = Query(default=None),
    execution_mode: str | None = Query(default=None, max_length=20),
    adapter: str | None = Query(default=None, max_length=50),
    user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagEvaluationSummary:
    groups = await service.summary(
        session,
        user=user,
        dataset_id=dataset_id,
        execution_mode=execution_mode,
        adapter=adapter,
    )
    return RagEvaluationSummary(
        groups=[EvaluationSummaryGroup.model_validate(group) for group in groups]
    )


@router.get(
    "/trends",
    response_model=RagEvaluationTrendsResponse,
    response_model_by_alias=False,
    summary="按数据集查看多轮迭代趋势（默认隔离 Badcase 子集）",
)
async def evaluation_trends(
    dataset_id: uuid.UUID = Query(...),
    dataset_version_id: uuid.UUID | None = Query(default=None),
    adapter: str | None = Query(default=None, max_length=50),
    include_subset_runs: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=50),
    user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagEvaluationTrendsResponse:
    points = await service.get_trends(
        session,
        user=user,
        dataset_id=dataset_id,
        dataset_version_id=dataset_version_id,
        adapter=adapter,
        include_subset_runs=include_subset_runs,
        limit=limit,
    )
    return RagEvaluationTrendsResponse(
        dataset_id=dataset_id,
        include_subset_runs=include_subset_runs,
        items=[RagEvaluationTrendPoint.model_validate(item) for item in points],
    )


@router.get(
    "/calibration",
    response_model=RagCalibrationResponse,
    response_model_by_alias=False,
    summary="Judge 人工校准与 Badcase 根因分布看板",
)
async def evaluation_calibration(
    dataset_id: uuid.UUID | None = Query(default=None),
    metric_name: CalibrationMetricName | None = Query(default=None),
    days: int = Query(default=30, ge=1, le=365),
    user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagCalibrationResponse:
    data = await service.get_calibration(
        session,
        user=user,
        dataset_id=dataset_id,
        metric_name=metric_name,
        days=days,
    )
    return RagCalibrationResponse(
        dataset_id=data["dataset_id"],
        days=data["days"],
        total_reviews=data["total_reviews"],
        confirmed_reviews=data["confirmed_reviews"],
        verdict_counts=data["verdict_counts"],
        root_cause_counts=data["root_cause_counts"],
        judge_error_rate=data["judge_error_rate"],
        score_alignment=RagCalibrationScoreAlignment.model_validate(data["score_alignment"]),
    )


@router.post(
    "/import-traces",
    response_model=RagByoImportResponse,
    response_model_by_alias=False,
    status_code=status.HTTP_202_ACCEPTED,
    summary="BYO-Traces 离线日志导入评测（202）",
)
async def import_byo_traces(
    payload: RagByoImportRequest,
    user: User = Depends(require_scopes("rag:eval", roles=WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagByoImportResponse:
    if payload.judge_metrics:
        await require_llm_credential(user=user, session=session)
    run, task, meta = await service.import_byo_traces(session, user=user, payload=payload)
    await enqueue.commit_and_dispatch(
        session,
        task,
        enqueue.enqueue_rag_evaluation,
        dispatch_id=str(run.id),
        extra_targets=(run,),
    )
    return RagByoImportResponse(
        run_id=run.id,
        task_id=task.id,
        status=run.status,
        matched_items=meta["matched_items"],
        unmatched_count=meta["unmatched_count"],
        with_contexts_count=meta["with_contexts_count"],
        detected_mode=meta["detected_mode"],
    )


@router.post(
    "/playground",
    response_model=RagPlaygroundResponse,
    response_model_by_alias=False,
    summary="单题 Playground 即时重跑与评分诊断",
)
async def run_rag_playground(
    payload: RagPlaygroundRequest,
    user: User = Depends(require_scopes("rag:eval", roles=WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagPlaygroundResponse:
    if service.needs_llm_credential(
        execution_mode=payload.execution_mode,
        judge_metrics=payload.judge_metrics,
        adapter=payload.adapter,
        synthesis_mode=payload.synthesis_mode,
        run_judge=payload.run_judge,
    ):
        await require_llm_credential(user=user, session=session)
    result = await rag_playground_service.run_playground(session, user=user, payload=payload)
    await session.commit()
    return result


@router.get(
    "/compare",
    response_model=RagCompareResponse,
    response_model_by_alias=False,
    summary="纵向复测对比（基线 Run vs 整改后 Run 四态迁移）",
)
async def compare_evaluations(
    baseline_run_id: uuid.UUID = Query(...),
    candidate_run_id: uuid.UUID = Query(...),
    user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagCompareResponse:
    data = await service.compare_runs(
        session,
        user=user,
        baseline_run_id=baseline_run_id,
        candidate_run_id=candidate_run_id,
    )
    return RagCompareResponse.model_validate(data)


@router.get(
    "/{run_id}",
    response_model=RagEvaluationRunRead,
    response_model_by_alias=False,
    summary="Run 详情（含 Task 状态、聚合）",
)
async def get_evaluation(
    run_id: uuid.UUID,
    user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagEvaluationRunRead:
    run = await service.get_run(session, user=user, run_id=run_id)
    task = (await _tasks_by_id(session, [run])).get(run.task_id) if run.task_id else None
    return _run_read(run, task)


@router.get(
    "/{run_id}/gate-report",
    response_model=RagGateReportResponse,
    response_model_by_alias=False,
    summary="获取 CI/CD 回归门禁判定报告（含结构化结论与 PR 评论 Markdown）",
)
async def get_evaluation_gate_report(
    run_id: uuid.UUID,
    baseline_run_id: uuid.UUID | None = Query(default=None),
    base_ui_url: str | None = Query(default=None, max_length=255),
    user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagGateReportResponse:
    report = await service.get_gate_report(
        session,
        user=user,
        run_id=run_id,
        baseline_run_id=baseline_run_id,
        base_ui_url=base_ui_url,
    )
    return RagGateReportResponse.model_validate(report)


@router.get(
    "/{run_id}/results",
    response_model=Page[RagEvaluationResultRead],
    response_model_by_alias=False,
    summary="Run 结果列表",
)
async def list_evaluation_results(
    run_id: uuid.UUID,
    metric_name: str | None = Query(default=None, max_length=40),
    result_status: str | None = Query(default=None, alias="status", max_length=20),
    dataset_item_id: uuid.UUID | None = Query(default=None),
    params: PaginationParams = Depends(pagination_params),
    user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> Page[RagEvaluationResultRead]:
    rows, pagination = await service.list_results(
        session,
        user=user,
        run_id=run_id,
        metric_name=metric_name,
        status=result_status,
        dataset_item_id=dataset_item_id,
        params=params,
    )
    return Page[RagEvaluationResultRead](
        items=[_result_read(row) for row in rows], pagination=pagination
    )


@router.get(
    "/{run_id}/failures",
    response_model=Page[RagEvaluationResultRead],
    response_model_by_alias=False,
    summary="失败样本（status=failed）",
)
async def list_evaluation_failures(
    run_id: uuid.UUID,
    metric_name: str | None = Query(default=None, max_length=40),
    params: PaginationParams = Depends(pagination_params),
    user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> Page[RagEvaluationResultRead]:
    rows, pagination = await service.list_results(
        session,
        user=user,
        run_id=run_id,
        metric_name=metric_name,
        status="failed",
        dataset_item_id=None,
        params=params,
    )
    return Page[RagEvaluationResultRead](
        items=[_result_read(row) for row in rows], pagination=pagination
    )


@router.post(
    "/{run_id}/retry",
    response_model=RagEvaluationCreated,
    response_model_by_alias=False,
    status_code=status.HTTP_202_ACCEPTED,
    summary="重试失败样本（新建 Run，保留历史）",
)
async def retry_evaluation(
    run_id: uuid.UUID,
    user: User = Depends(require_scopes("rag:eval", roles=WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagEvaluationCreated:
    run, task = await service.retry_run(session, user=user, run_id=run_id)
    await enqueue.commit_and_dispatch(
        session,
        task,
        enqueue.enqueue_rag_evaluation,
        dispatch_id=str(run.id),
        extra_targets=(run,),
    )
    return RagEvaluationCreated(run_id=run.id, task_id=task.id, status=run.status)


@router.post(
    "/{run_id}/rerun-badcases",
    response_model=RagEvaluationCreated,
    response_model_by_alias=False,
    status_code=status.HTTP_202_ACCEPTED,
    summary="针对 Badcase 发起调参专项回归（202）",
)
async def rerun_evaluation_badcases(
    run_id: uuid.UUID,
    payload: RagBadcaseRerunRequest = Body(default_factory=RagBadcaseRerunRequest),
    user: User = Depends(require_scopes("rag:eval", roles=WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagEvaluationCreated:
    parent = await service.get_run(session, user=user, run_id=run_id)
    parent_judge_metrics = (parent.judge_config or {}).get("metrics") or []
    effective_synthesis = payload.synthesis_mode or (parent.retrieval_config or {}).get(
        "synthesis_mode"
    )
    if service.needs_llm_credential(
        execution_mode=parent.execution_mode,
        judge_metrics=parent_judge_metrics,
        adapter=parent.adapter,
        synthesis_mode=effective_synthesis,
    ):
        await require_llm_credential(user=user, session=session)
    run, task = await service.rerun_badcases(session, user=user, run_id=run_id, payload=payload)
    await enqueue.commit_and_dispatch(
        session,
        task,
        enqueue.enqueue_rag_evaluation,
        dispatch_id=str(run.id),
        extra_targets=(run,),
    )
    return RagEvaluationCreated(run_id=run.id, task_id=task.id, status=run.status)


@router.post(
    "/{run_id}/cancel",
    response_model=RagEvaluationRunRead,
    response_model_by_alias=False,
    summary="取消评测",
)
async def cancel_evaluation(
    run_id: uuid.UUID,
    user: User = Depends(require_scopes("rag:eval", roles=WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagEvaluationRunRead:
    run = await service.cancel_run(session, user=user, run_id=run_id)
    task = (await _tasks_by_id(session, [run])).get(run.task_id) if run.task_id else None
    return _run_read(run, task)


@router.get(
    "/{run_id}/reviews",
    response_model=RagCaseReviewListResponse,
    response_model_by_alias=False,
    summary="Run 下单条 Case 人工复核列表与根因汇总",
)
async def list_case_reviews(
    run_id: uuid.UUID,
    user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagCaseReviewListResponse:
    reviews, review_summary = await service.list_case_reviews(session, user=user, run_id=run_id)
    return RagCaseReviewListResponse(
        items=[RagCaseReviewRead.model_validate(row, from_attributes=True) for row in reviews],
        summary=RagCaseReviewSummary.model_validate(review_summary),
    )


@router.put(
    "/{run_id}/cases/{item_id}/review",
    response_model=RagCaseReviewRead,
    response_model_by_alias=False,
    summary="保存单条 Case 的人工判定与 Badcase 根因",
)
async def upsert_case_review(
    run_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: RagCaseReviewUpsert,
    user: User = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagCaseReviewRead:
    review = await service.upsert_case_review(
        session, user=user, run_id=run_id, item_id=item_id, payload=payload
    )
    return RagCaseReviewRead.model_validate(review, from_attributes=True)


@router.post(
    "/{run_id}/cases/{item_id}/promote-gap",
    response_model=RagPromoteGapResponse,
    response_model_by_alias=False,
    summary="将 Badcase 一键转为知识盲区待补录条目",
)
async def promote_case_to_gap(
    run_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: RagPromoteGapRequest = Body(default_factory=RagPromoteGapRequest),
    user: User = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagPromoteGapResponse:
    gap, review = await service.promote_case_to_knowledge_gap(
        session, user=user, run_id=run_id, item_id=item_id, payload=payload
    )
    return RagPromoteGapResponse(
        gap_id=gap.id,
        datasource_id=gap.datasource_id,
        question=gap.question,
        review=RagCaseReviewRead.model_validate(review, from_attributes=True),
    )


@router.get(
    "/{run_id}/remediation-plan",
    response_model=None,
    summary="导出《RAG 知识库优化整改清单》（JSON / Markdown / CSV）",
)
async def get_remediation_plan(
    run_id: uuid.UUID,
    export_format: Literal["json", "markdown", "csv"] = Query(default="json", alias="format"),
    user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> Any:
    plan = await service.get_remediation_plan(session, user=user, run_id=run_id)
    if export_format == "markdown":
        return Response(
            content=render_remediation_markdown(plan),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="remediation-{run_id}.md"'},
        )
    if export_format == "csv":
        return Response(
            content=render_remediation_csv(plan),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="remediation-{run_id}.csv"'},
        )
    return JSONResponse(
        content=RagRemediationPlanResponse.model_validate(plan).model_dump(
            mode="json", by_alias=False
        )
    )
