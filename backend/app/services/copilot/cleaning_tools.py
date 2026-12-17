"""数据清洗模块 Copilot 只读工具集（Phase 5A）。"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PaginationParams
from app.ports.copilot import CopilotToolPort, CopilotToolResult, CopilotToolSpec
from app.repositories import cleaned_data as cleaned_repo
from app.repositories import task as task_repo


def _clip(text: str | None, limit: int = 240) -> str:
    raw = (text or "").strip()
    if len(raw) <= limit:
        return raw
    return raw[:limit] + "…"


def _record_citation(row: Any) -> dict[str, Any]:
    score = getattr(row, "quality_score", None)
    score_txt = f"{score:.0f}分" if isinstance(score, (int, float)) else "未评分"
    short = str(row.id)[:8]
    return {
        "kind": "cleaned_record",
        "id": str(row.id),
        "label": f"记录 #{short} · {score_txt}",
        "meta": {
            "datasource_id": str(row.datasource_id),
            "quality_score": score,
            "review_status": getattr(row, "review_status", None),
            "issues": list(getattr(row, "issues", None) or []),
        },
    }


class CleaningToolAdapter(CopilotToolPort):
    """绑定单一数据源的确定性只读清洗工具集。"""

    def __init__(
        self,
        *,
        session: AsyncSession,
        datasource_id: uuid.UUID,
        datasource_name: str,
        sample_limit: int = 20,
    ) -> None:
        self._session = session
        self._datasource_id = datasource_id
        self._datasource_name = datasource_name
        self._sample_limit = max(5, min(50, sample_limit))

    def list_tools(self) -> tuple[CopilotToolSpec, ...]:
        return (
            CopilotToolSpec(
                name="get_cleaning_overview",
                label="查询清洗质量概览",
                description="获取当前数据源的清洗总条数、平均质量分、三区分流、审核进度与分数段分布。",
                parameters={"type": "object", "properties": {}},
            ),
            CopilotToolSpec(
                name="get_issue_breakdown",
                label="统计异常问题分布",
                description="按问题标签（如 duplicate、pii_redacted、empty_ai_response 等）统计出现次数。",
                parameters={"type": "object", "properties": {}},
            ),
            CopilotToolSpec(
                name="sample_cleaned_records",
                label="抽样查看清洗对话",
                description="按质量分区间、问题类型、审核状态或关键词抽样查询具体清洗记录并返回证据引用。",
                parameters={
                    "type": "object",
                    "properties": {
                        "min_score": {"type": "number", "description": "最低质量分（0-100）"},
                        "max_score": {"type": "number", "description": "最高质量分（0-100）"},
                        "issue": {
                            "type": "string",
                            "description": "问题标签，如 duplicate / empty_ai_response",
                        },
                        "review_status": {
                            "type": "string",
                            "enum": ["pending", "approved", "discarded"],
                            "description": "人工审核状态",
                        },
                        "keyword": {"type": "string", "description": "消息关键词"},
                        "limit": {"type": "integer", "description": "返回条数上限"},
                    },
                },
            ),
            CopilotToolSpec(
                name="get_cleaned_record_detail",
                label="查看单条清洗记录详情",
                description="按 record_id 查看清洗前后对话全文、质量分、问题标签与审核备注。",
                parameters={
                    "type": "object",
                    "properties": {
                        "record_id": {"type": "string", "description": "清洗记录 UUID"},
                    },
                    "required": ["record_id"],
                },
            ),
            CopilotToolSpec(
                name="get_cleaning_tasks_summary",
                label="查询近期清洗/转写任务",
                description="查看当前数据源最近 10 条清洗与转写任务的状态、进度与失败原因。",
                parameters={"type": "object", "properties": {}},
            ),
        )

    async def execute(self, name: str, arguments: dict[str, Any]) -> CopilotToolResult:
        if name == "get_cleaning_overview":
            return await self._overview()
        if name == "get_issue_breakdown":
            return await self._issue_breakdown()
        if name == "sample_cleaned_records":
            return await self._sample_records(arguments)
        if name == "get_cleaned_record_detail":
            return await self._record_detail(arguments)
        if name == "get_cleaning_tasks_summary":
            return await self._tasks_summary()
        return CopilotToolResult(
            summary=f"未知工具：{name}",
            data={"error": f"unknown tool: {name}"},
            is_error=True,
        )

    async def build_fallback_context(self) -> dict[str, Any]:
        overview = await self._overview()
        issues = await self._issue_breakdown()
        samples = await self._sample_records({"max_score": 75, "limit": min(8, self._sample_limit)})
        return {
            "overview": overview.data,
            "issues": issues.data,
            "sample_records": samples.data.get("items", []),
        }

    async def _overview(self) -> CopilotToolResult:
        total, avg_score = await cleaned_repo.stats_for_datasource(
            self._session, self._datasource_id
        )
        review = await cleaned_repo.review_summary_for_datasource(
            self._session, self._datasource_id
        )
        buckets = await cleaned_repo.score_buckets_for_datasource(
            self._session, self._datasource_id
        )
        data = {
            "datasource_id": str(self._datasource_id),
            "datasource_name": self._datasource_name,
            "active_total": total,
            "avg_quality_score": round(avg_score, 2),
            "score_buckets": buckets,
            "review_summary": review,
        }
        return CopilotToolResult(
            summary=f"有效清洗 {total} 条，均分 {avg_score:.1f}，待审 {review.get('pending', 0)} 条",
            data=data,
        )

    async def _issue_breakdown(self) -> CopilotToolResult:
        counts = await cleaned_repo.issue_breakdown_for_datasource(
            self._session, self._datasource_id
        )
        top = sorted(counts.items(), key=lambda x: x[1], reverse=True)
        return CopilotToolResult(
            summary=f"共识别 {len(top)} 类异常标签",
            data={"issues": dict(top)},
        )

    async def _sample_records(self, args: dict[str, Any]) -> CopilotToolResult:
        req_limit = args.get("limit")
        limit = min(
            int(req_limit) if isinstance(req_limit, int) and req_limit > 0 else 10,
            self._sample_limit,
        )
        params = PaginationParams(page=1, limit=limit, sort="quality_score")
        rows, pagination = await cleaned_repo.list_for_datasource(
            self._session,
            self._datasource_id,
            params=params,
            quality_score_min=args.get("min_score"),
            quality_score_max=args.get("max_score"),
            issue=args.get("issue") or None,
            search=args.get("keyword") or None,
            review_status=args.get("review_status") or None,
        )
        items = [
            {
                "id": str(r.id),
                "quality_score": r.quality_score,
                "review_status": r.review_status,
                "issues": list(r.issues or []),
                "user_message": _clip(r.user_message, 200),
                "ai_response": _clip(r.ai_response, 220),
            }
            for r in rows
        ]
        citations = tuple(_record_citation(r) for r in rows)
        return CopilotToolResult(
            summary=f"命中 {pagination.total} 条，返回 {len(items)} 条抽样记录",
            data={"total_matched": pagination.total, "items": items},
            citations=citations,
        )

    async def _record_detail(self, args: dict[str, Any]) -> CopilotToolResult:
        raw_id = str(args.get("record_id") or "").strip()
        try:
            rec_id = uuid.UUID(raw_id)
        except ValueError:
            return CopilotToolResult(
                summary="record_id 格式非法",
                data={"error": "invalid UUID"},
                is_error=True,
            )
        row = await cleaned_repo.get(self._session, rec_id)
        if row is None or row.datasource_id != self._datasource_id:
            return CopilotToolResult(
                summary="未找到对应清洗记录",
                data={"error": "not found"},
                is_error=True,
            )
        data = {
            "id": str(row.id),
            "quality_score": row.quality_score,
            "review_status": row.review_status,
            "review_note": row.review_note,
            "issues": list(row.issues or []),
            "user_message": _clip(row.user_message, 600),
            "ai_response": _clip(row.ai_response, 600),
            "original_user_message": _clip(row.original_user_message, 400),
            "original_ai_response": _clip(row.original_ai_response, 400),
        }
        return CopilotToolResult(
            summary=f"已获取记录 #{str(row.id)[:8]}（{row.quality_score} 分）",
            data=data,
            citations=(_record_citation(row),),
        )

    async def _tasks_summary(self) -> CopilotToolResult:
        rows = await task_repo.list_recent_for_datasource(
            self._session, self._datasource_id, limit=10
        )
        items = [
            {
                "id": str(t.id),
                "task_type": t.task_type,
                "status": t.status,
                "progress": t.progress,
                "current_step": t.current_step,
                "error_message": _clip(t.error_message, 200) if t.error_message else None,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in rows
        ]
        return CopilotToolResult(
            summary=f"最近共 {len(items)} 条处理任务",
            data={"tasks": items},
        )


__all__ = ["CleaningToolAdapter"]
