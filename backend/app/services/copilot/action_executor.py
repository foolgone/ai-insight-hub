"""Phase 5B HITL 确认动作执行器（仅在用户显式点击确认后执行写操作）。

设计约束（对齐 AGENTS.md）：
- 不直接写 ``sqlalchemy.select``，所有数据读取走 ``app/repositories`` 与既有用例 Service；
- 不 import ``app.composition`` 或 ``app.tasks``，需要入队的任务交由外层调用方在提交后派发。
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from app.core.errors import FrameworkErrorCode
from app.core.exceptions import AIInsightHubException
from app.models import CopilotSession, RagEvaluationRun, Task, User
from app.models.qa_dataset import QaDataset, QaDatasetItem, QaDatasetVersion
from app.repositories import qa_dataset as qa_repo
from app.repositories import rag_evaluation as eval_repo
from app.schemas.cleaned_data import (
    CleanedDataBatchReviewByFilterRequest,
    CleanedDataBatchReviewRequest,
)
from app.schemas.qa_dataset import EXPECTED_BEHAVIORS, PROBE_TYPES, QaDatasetCreate
from app.schemas.rag_evaluation import RagBadcaseRerunRequest, RagPromoteGapRequest
from app.services import audit_service, cleaning_service, qa_dataset_service, rag_evaluation_service


@dataclass(slots=True)
class ActionExecutionOutcome:
    """动作卡片执行结果：包含更新后的卡片与可选的待派发评测任务。"""

    card: dict[str, Any]
    dispatch_rag_eval: tuple[RagEvaluationRun, Task] | None = None


def _bad_request(message: str) -> AIInsightHubException:
    return AIInsightHubException(message, code=FrameworkErrorCode.BAD_REQUEST, status_code=422)


def _merge_payload(
    base_payload: dict[str, Any],
    override: dict[str, Any] | None,
) -> dict[str, Any]:
    merged = dict(base_payload)
    if override:
        for key, value in override.items():
            merged[key] = value
    return merged


async def _resolve_or_create_draft_version(
    session: Any,
    *,
    user: User,
    dataset: QaDataset,
    note: str,
) -> tuple[QaDatasetVersion, bool]:
    versions = await qa_repo.list_versions(session, dataset.id)
    draft = next((v for v in versions if v.status == qa_dataset_service.DRAFT), None)
    if draft is not None:
        return draft, False
    latest_published = next((v for v in versions if v.status == qa_dataset_service.PUBLISHED), None)
    created = await qa_dataset_service.create_version(
        session,
        user=user,
        dataset_id=dataset.id,
        note=note,
        from_version_id=latest_published.id if latest_published else None,
    )
    return created, True


async def _upsert_draft_qa_items(
    session: Any,
    *,
    user: User,
    scope_session: CopilotSession,
    action_id: str,
    dataset: QaDataset,
    raw_items: Sequence[Any],
    version_note: str,
) -> dict[str, Any]:
    normalized_items = [
        entry
        for entry in raw_items[:20]
        if isinstance(entry, dict) and str(entry.get("query") or "").strip()
    ]
    if not normalized_items:
        raise _bad_request("请至少保留 1 条有效考题再执行写入")

    version, created_draft = await _resolve_or_create_draft_version(
        session, user=user, dataset=dataset, note=version_note
    )

    inserted = 0
    skipped = 0
    short_aid = action_id.replace("-", "")[:8] or "copilot"
    for idx, entry in enumerate(normalized_items, start=1):
        query_text = str(entry["query"]).strip()[:10000]
        gold_answer_raw = entry.get("gold_answer")
        gold_answer = (
            str(gold_answer_raw).strip()[:20000] if gold_answer_raw is not None else None
        ) or None

        ev_text = str(entry.get("gold_evidence_text") or "").strip()
        gold_evidence = [{"evidence_text": ev_text[:5000]}] if len(ev_text) >= 10 else []

        meta: dict[str, Any] = {
            "source_action_id": action_id,
            "source_scope_type": scope_session.scope_type,
            "source_scope_id": str(scope_session.scope_id),
        }
        eb = entry.get("expected_behavior")
        if eb in EXPECTED_BEHAVIORS:
            meta["expected_behavior"] = eb
        pt = entry.get("probe_type")
        if pt in PROBE_TYPES:
            meta["probe_type"] = pt
        if entry.get("record_id"):
            meta["source_record_id"] = str(entry["record_id"])

        row = QaDatasetItem(
            version_id=version.id,
            item_key=f"COPILOT-{short_aid}-{idx:02d}"[:80],
            query=query_text,
            gold_answer=gold_answer,
            gold_evidence=gold_evidence,
            category=str(entry.get("category") or "").strip()[:100] or None,
            difficulty=str(entry.get("difficulty") or "").strip()[:20] or None,
            source="copilot_hitl",
            split="test",
            item_metadata=meta,
        )
        was_inserted = await qa_repo.insert_item_ignore_conflict(session, row)
        if was_inserted:
            inserted += 1
        else:
            skipped += 1

    total_count = await qa_repo.count_items(session, version.id)
    await qa_repo.update_version_counts(session, version, item_count=total_count)
    return {
        "dataset_id": str(dataset.id),
        "dataset_name": dataset.name,
        "version_id": str(version.id),
        "version_number": version.version,
        "inserted_count": inserted,
        "skipped_count": skipped,
        "created_draft_version": created_draft,
        "redirect_url": f"/qa-datasets?dataset={dataset.id}",
    }


async def execute_action_card(
    session: Any,
    *,
    user: User,
    scope_session: CopilotSession,
    card: dict[str, Any],
    payload_override: dict[str, Any] | None = None,
) -> ActionExecutionOutcome:
    """按 action_type 分发执行已获人工确认的 Copilot 动作卡片。"""
    action_id = str(card.get("action_id") or "")
    action_type = str(card.get("action_type") or "")
    merged = _merge_payload(dict(card.get("payload") or {}), payload_override)

    dispatch_rag_eval: tuple[RagEvaluationRun, Task] | None = None
    result: dict[str, Any]

    if action_type == "rerun_badcases":
        raw_item_ids = merged.get("item_ids")
        parsed_item_ids: list[uuid.UUID] | None = None
        if isinstance(raw_item_ids, list) and raw_item_ids:
            try:
                parsed_item_ids = [uuid.UUID(str(x)) for x in raw_item_ids]
            except ValueError as exc:
                raise _bad_request("item_ids 包含非法 UUID") from exc

        req_kwargs: dict[str, Any] = {
            "scope": merged.get("scope") or "both",
            "item_ids": parsed_item_ids,
        }
        for field_name in (
            "top_k",
            "retrieval_mode",
            "hybrid_alpha",
            "score_threshold",
            "synthesis_mode",
            "temperature",
            "prompt_template",
            "system_prompt",
        ):
            if merged.get(field_name) is not None:
                req_kwargs[field_name] = merged[field_name]
        try:
            rerun_req = RagBadcaseRerunRequest(**req_kwargs)
        except Exception as exc:
            raise _bad_request(f"重跑参数校验失败：{exc}") from exc

        run, task = await rag_evaluation_service.rerun_badcases(
            session, user=user, run_id=scope_session.scope_id, payload=rerun_req
        )
        dispatch_rag_eval = (run, task)
        result = {
            "run_id": str(run.id),
            "task_id": str(task.id),
            "status": run.status,
            "total_items": run.total_items,
            "redirect_url": f"/rag-evaluations/{run.id}",
        }

    elif action_type == "add_qa_draft_items":
        raw_ds_id = merged.get("dataset_id")
        if raw_ds_id:
            try:
                ds_id = uuid.UUID(str(raw_ds_id))
            except ValueError as exc:
                raise _bad_request("dataset_id 格式非法") from exc
        else:
            parent_run = await eval_repo.get_run(session, scope_session.scope_id)
            if parent_run is None or parent_run.dataset_id is None:
                raise _bad_request("关联评测 Run 不存在或未绑定数据集")
            ds_id = parent_run.dataset_id
        target_dataset = await qa_repo.get_dataset(session, ds_id)
        if target_dataset is None or (user.role != "admin" and target_dataset.user_id != user.id):
            raise _bad_request("目标 QA 数据集不存在或无权访问")
        result = await _upsert_draft_qa_items(
            session,
            user=user,
            scope_session=scope_session,
            action_id=action_id,
            dataset=target_dataset,
            raw_items=merged.get("items") or [],
            version_note="由 RAG Copilot 补充考题自动创建草稿",
        )

    elif action_type == "extract_qa_draft_items":
        raw_ds_id = merged.get("dataset_id")
        extract_dataset: QaDataset | None = None
        if raw_ds_id:
            try:
                ds_id = uuid.UUID(str(raw_ds_id))
            except ValueError as exc:
                raise _bad_request("dataset_id 格式非法") from exc
            extract_dataset = await qa_repo.get_dataset(session, ds_id)
            if extract_dataset is None or (
                user.role != "admin" and extract_dataset.user_id != user.id
            ):
                raise _bad_request("目标 QA 数据集不存在或无权访问")
        else:
            ds_name = str(merged.get("new_dataset_name") or "").strip()[:200]
            if not ds_name:
                ds_name = f"数据清洗考题集 · {str(scope_session.scope_id)[:8]}"
            extract_dataset = await qa_repo.get_dataset_by_name(session, user.id, ds_name)
            if extract_dataset is None:
                extract_dataset = await qa_dataset_service.create_dataset(
                    session,
                    user=user,
                    payload=QaDatasetCreate(
                        name=ds_name,
                        description="由数据清洗 Copilot 提炼生成",
                        source_type="conv",
                    ),
                )
        result = await _upsert_draft_qa_items(
            session,
            user=user,
            scope_session=scope_session,
            action_id=action_id,
            dataset=extract_dataset,
            raw_items=merged.get("items") or [],
            version_note="由数据清洗 Copilot 提炼自动创建草稿",
        )

    elif action_type == "record_knowledge_gap":
        try:
            item_id = uuid.UUID(str(merged.get("item_id")))
        except ValueError as exc:
            raise _bad_request("item_id 格式非法") from exc
        raw_ds = merged.get("datasource_id")
        gap_ds_id: uuid.UUID | None = None
        if raw_ds:
            try:
                gap_ds_id = uuid.UUID(str(raw_ds))
            except ValueError as exc:
                raise _bad_request("datasource_id 格式非法") from exc
        raw_prio = merged.get("priority")
        priority: Literal["high", "medium", "low"] = (
            raw_prio if raw_prio in ("high", "medium", "low") else "high"
        )
        gap, _review = await rag_evaluation_service.promote_case_to_knowledge_gap(
            session,
            user=user,
            run_id=scope_session.scope_id,
            item_id=item_id,
            payload=RagPromoteGapRequest(datasource_id=gap_ds_id, priority=priority),
        )
        result = {
            "gap_id": str(gap.id),
            "datasource_id": str(gap.datasource_id),
            "question": gap.question,
            "redirect_url": "/knowledge-base",
        }

    elif action_type == "batch_review_cleaned_data":
        review_status = merged.get("review_status")
        if review_status not in ("approved", "discarded"):
            raise _bad_request("review_status 必须为 approved 或 discarded")
        review_note = (
            str(merged["review_note"]).strip()[:1000] if merged.get("review_note") else None
        )
        raw_record_ids = merged.get("record_ids")
        if isinstance(raw_record_ids, list) and raw_record_ids:
            try:
                parsed_ids = [uuid.UUID(str(x)) for x in raw_record_ids[:200]]
            except ValueError as exc:
                raise _bad_request("record_ids 包含非法 UUID") from exc
            updated = await cleaning_service.batch_review_cleaned_data(
                session,
                user=user,
                datasource_id=scope_session.scope_id,
                payload=CleanedDataBatchReviewRequest(
                    ids=parsed_ids,
                    review_status=review_status,
                    review_note=review_note,
                ),
            )
        else:
            filters = merged.get("filters")
            if not isinstance(filters, dict) or not any(
                filters.get(k) not in (None, "")
                for k in ("min_score", "max_score", "issue", "current_review_status", "search")
            ):
                raise _bad_request("缺少筛选条件，禁止无条件批量审核")
            updated = await cleaning_service.batch_review_cleaned_data_by_filter(
                session,
                user=user,
                datasource_id=scope_session.scope_id,
                payload=CleanedDataBatchReviewByFilterRequest(
                    review_status=review_status,
                    review_note=review_note,
                    quality_score_min=filters.get("min_score"),
                    quality_score_max=filters.get("max_score"),
                    issue=filters.get("issue"),
                    search=filters.get("search"),
                    current_review_status=filters.get("current_review_status"),
                ),
            )
        result = {
            "updated_count": updated,
            "review_status": review_status,
        }

    else:
        raise _bad_request(f"不支持的动作类型：{action_type}")

    await audit_service.record_high_risk(
        session,
        action=f"copilot.action.{action_type}",
        resource_type="copilot_action",
        user_id=user.id,
        resource_id=scope_session.scope_id,
        after=result,
        details={
            "action_id": action_id,
            "scope_type": scope_session.scope_type,
        },
    )

    updated_card = dict(card)
    updated_card["payload"] = merged
    updated_card["status"] = "executed"
    updated_card["result"] = result
    updated_card["error_message"] = None
    updated_card["executed_at"] = datetime.now(timezone.utc).isoformat()
    return ActionExecutionOutcome(card=updated_card, dispatch_rag_eval=dispatch_rag_eval)


__all__ = ["ActionExecutionOutcome", "execute_action_card"]
