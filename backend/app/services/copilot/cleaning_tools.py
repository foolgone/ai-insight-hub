"""数据清洗模块 Copilot 只读工具集（Phase 5A）。"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PaginationParams
from app.ports.copilot import CopilotToolPort, CopilotToolResult, CopilotToolSpec
from app.repositories import cleaned_data as cleaned_repo
from app.repositories import qa_dataset as qa_repo
from app.repositories import task as task_repo
from app.services import cleaned_data_export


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
        enable_hitl_actions: bool = False,
        user_id: uuid.UUID | None = None,
    ) -> None:
        self._session = session
        self._datasource_id = datasource_id
        self._datasource_name = datasource_name
        self._sample_limit = max(5, min(50, sample_limit))
        self._enable_hitl_actions = enable_hitl_actions
        self._user_id = user_id

    def list_tools(self) -> tuple[CopilotToolSpec, ...]:
        readonly_tools = (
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
                        "triage_zone": {
                            "type": "string",
                            "enum": ["green", "gray", "red"],
                            "description": "三区分流筛选（green 高质量 / gray 待复核 / red 异常低分）",
                        },
                        "has_issues": {
                            "type": "boolean",
                            "description": "是否仅查询含问题标签（true）或无问题（false）记录",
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
            CopilotToolSpec(
                name="export_cleaned_data",
                label="生成清洗数据导出卡片",
                description=(
                    "按筛选条件统计命中条数并生成清洗数据自定义导出下载卡片（支持 md / csv / xlsx / jsonl，"
                    "预设模板 audit / rag_kb / qa_eval / custom，自定义 fields 字段列表，"
                    "以及安全占位符 custom_template）。当用户要求导出、下载、按自定义格式整理文档时调用。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "format": {
                            "type": "string",
                            "enum": ["md", "csv", "xlsx", "jsonl"],
                            "description": "默认导出格式（默认 md）",
                        },
                        "template": {
                            "type": "string",
                            "enum": ["audit", "rag_kb", "qa_eval", "custom"],
                            "description": (
                                "导出模板：audit 复核审计版（默认）/ rag_kb 纯净知识库版 / "
                                "qa_eval 评测集导入版 / custom 自定义占位符模板"
                            ),
                        },
                        "fields": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "enum": list(cleaned_data_export.ALLOWED_EXPORT_FIELDS.keys()),
                            },
                            "description": "可选自定义导出字段白名单（如 ['user_message', 'ai_response']）",
                        },
                        "custom_template": {
                            "type": "string",
                            "description": (
                                "自定义单条 Markdown 渲染模板"
                                "（如 '### Q{index}: {user_message}\\n{ai_response}'），安全占位符："
                                + " / ".join(
                                    f"{{{p}}}"
                                    for p in cleaned_data_export.ALLOWED_TEMPLATE_PLACEHOLDERS
                                )
                            ),
                        },
                        "triage_zone": {
                            "type": "string",
                            "enum": ["green", "gray", "red"],
                            "description": "可选三区分流筛选",
                        },
                        "review_status": {
                            "type": "string",
                            "enum": ["pending", "approved", "discarded"],
                            "description": "可选人工审核状态筛选",
                        },
                        "min_score": {"type": "number", "description": "最低质量分（0-100）"},
                        "max_score": {"type": "number", "description": "最高质量分（0-100）"},
                        "has_issues": {"type": "boolean", "description": "是否仅导含有/不含问题记录"},
                        "issue": {"type": "string", "description": "问题标签筛选"},
                        "keyword": {"type": "string", "description": "用户消息或 AI 回复关键词"},
                        "include_original": {
                            "type": "boolean",
                            "description": "是否包含清洗前原文对照（默认 false）",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "最多导出条数（1-5000，默认 2000）",
                        },
                    },
                },
            ),
        )
        if not self._enable_hitl_actions:
            return readonly_tools
        hitl_tools = (
            CopilotToolSpec(
                name="propose_batch_review_cleaned_data",
                label="生成批量复核清洗记录确认卡片",
                description=(
                    "按选中 record_ids 或明确筛选条件生成批量通过/丢弃清洗记录的确认卡片" "（仅生成卡片预览受影响条数，确认后才更新数据库）。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "review_status": {
                            "type": "string",
                            "enum": ["approved", "discarded"],
                            "description": "目标审核状态（approved 通过 / discarded 丢弃）",
                        },
                        "record_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "显式指定的清洗记录 UUID 列表（与筛选条件二选一）",
                        },
                        "min_score": {"type": "number", "description": "筛选条件：最低质量分"},
                        "max_score": {"type": "number", "description": "筛选条件：最高质量分"},
                        "issue": {"type": "string", "description": "筛选条件：问题标签"},
                        "current_review_status": {
                            "type": "string",
                            "enum": ["pending", "approved", "discarded"],
                        },
                        "search": {"type": "string", "description": "筛选条件：消息关键词"},
                        "review_note": {"type": "string", "description": "批量审核备注"},
                        "reason": {"type": "string", "description": "操作建议理由"},
                    },
                    "required": ["review_status"],
                },
            ),
            CopilotToolSpec(
                name="propose_extract_qa_draft_items",
                label="生成提炼 QA 考题草稿确认卡片",
                description=("从优质/典型清洗对话 record_ids 提炼 QA 考题草稿卡片，用户确认目标数据集后写入 draft 版本。"),
                parameters={
                    "type": "object",
                    "properties": {
                        "record_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "1–20 条清洗记录 UUID",
                        },
                        "dataset_id": {"type": "string", "description": "可选目标 QA 数据集 UUID"},
                        "new_dataset_name": {"type": "string", "description": "未选已有数据集时的新建名称"},
                        "reason": {"type": "string", "description": "提炼理由"},
                    },
                    "required": ["record_ids"],
                },
            ),
        )
        return readonly_tools + hitl_tools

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
        if name == "export_cleaned_data":
            return await self._export_cleaned_data(arguments)
        if name.startswith("propose_"):
            if not self._enable_hitl_actions:
                return CopilotToolResult(
                    summary="当前为只读模式，禁止生成动作卡片",
                    data={"error": "hitl actions disabled in readonly mode"},
                    is_error=True,
                )
            if name == "propose_batch_review_cleaned_data":
                return await self._propose_batch_review(arguments)
            if name == "propose_extract_qa_draft_items":
                return await self._propose_extract_qa_draft(arguments)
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
        default_limit = min(20, self._sample_limit)
        limit = min(
            int(req_limit) if isinstance(req_limit, int) and req_limit > 0 else default_limit,
            self._sample_limit,
        )
        raw_zone = str(args.get("triage_zone") or "").strip() or None
        triage_zone = raw_zone if raw_zone in ("green", "gray", "red") else None
        has_issues = args.get("has_issues") if isinstance(args.get("has_issues"), bool) else None
        params = PaginationParams(page=1, limit=limit, sort="quality_score")
        rows, pagination = await cleaned_repo.list_for_datasource(
            self._session,
            self._datasource_id,
            params=params,
            quality_score_min=args.get("min_score"),
            quality_score_max=args.get("max_score"),
            has_issues=has_issues,
            issue=args.get("issue") or None,
            search=args.get("keyword") or None,
            triage_zone=triage_zone,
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

    async def _export_cleaned_data(self, args: dict[str, Any]) -> CopilotToolResult:
        raw_fmt = str(args.get("format") or "md").strip().lower()
        if raw_fmt not in cleaned_data_export.EXPORT_FORMAT_META:
            return CopilotToolResult(
                summary=f"不支持的导出格式：{raw_fmt}（可选 md / csv / xlsx / jsonl）",
                data={"error": "invalid format", "allowed_formats": ["md", "csv", "xlsx", "jsonl"]},
                is_error=True,
            )
        export_fmt: cleaned_data_export.ExportFormat = raw_fmt  # type: ignore[assignment]

        raw_tpl = str(args.get("template") or "audit").strip().lower()
        if raw_tpl not in cleaned_data_export.EXPORT_TEMPLATE_META:
            return CopilotToolResult(
                summary=f"不支持的导出模板：{raw_tpl}（可选 audit / rag_kb / qa_eval / custom）",
                data={
                    "error": "invalid template",
                    "allowed_templates": list(cleaned_data_export.EXPORT_TEMPLATE_META.keys()),
                },
                is_error=True,
            )
        custom_template = str(args.get("custom_template") or "").strip()[:2000] or None
        export_template: cleaned_data_export.ExportTemplate = (
            "custom" if custom_template else raw_tpl  # type: ignore[assignment]
        )
        if export_fmt == "md" and export_template == "custom" and not custom_template:
            return CopilotToolResult(
                summary="选择自定义模板（custom）时请提供 custom_template 内容",
                data={"error": "custom_template required"},
                is_error=True,
            )

        raw_fields = args.get("fields")
        validated_fields: list[str] | None = None
        if isinstance(raw_fields, list) and raw_fields:
            try:
                validated_fields = cleaned_data_export.normalize_export_fields(
                    [str(f) for f in raw_fields],
                    template=export_template,
                    include_original=bool(args.get("include_original", False)),
                )
            except ValueError as exc:
                return CopilotToolResult(
                    summary=str(exc),
                    data={
                        "error": "invalid fields",
                        "allowed_fields": list(cleaned_data_export.ALLOWED_EXPORT_FIELDS.keys()),
                    },
                    is_error=True,
                )

        raw_limit = args.get("limit")
        try:
            parsed_limit = (
                int(raw_limit)
                if raw_limit is not None
                else cleaned_data_export.DEFAULT_EXPORT_LIMIT
            )
        except (TypeError, ValueError):
            parsed_limit = cleaned_data_export.DEFAULT_EXPORT_LIMIT
        limit = max(1, min(cleaned_data_export.MAX_EXPORT_LIMIT, parsed_limit))

        min_score = args.get("min_score")
        max_score = args.get("max_score")
        has_issues = args.get("has_issues") if isinstance(args.get("has_issues"), bool) else None
        issue = str(args.get("issue") or "").strip() or None
        keyword = str(args.get("keyword") or "").strip() or None
        raw_zone = str(args.get("triage_zone") or "").strip() or None
        triage_zone = raw_zone if raw_zone in ("green", "gray", "red") else None
        raw_rev = str(args.get("review_status") or "").strip() or None
        review_status = raw_rev if raw_rev in ("pending", "approved", "discarded") else None
        include_original = bool(args.get("include_original", False))

        preview_rows, total_matched = await cleaned_repo.list_for_export(
            self._session,
            self._datasource_id,
            quality_score_min=min_score,
            quality_score_max=max_score,
            has_issues=has_issues,
            issue=issue,
            search=keyword,
            triage_zone=triage_zone,
            review_status=review_status,
            limit=min(3, limit),
        )
        if total_matched == 0:
            return CopilotToolResult(
                summary="当前筛选条件下没有可导出的清洗记录（0 条），请放宽条件后重试",
                data={"matched_count": 0, "export_count": 0},
            )

        filters: dict[str, Any] = {}
        if triage_zone is not None:
            filters["triage_zone"] = triage_zone
        if review_status is not None:
            filters["review_status"] = review_status
        if min_score is not None:
            filters["quality_score_min"] = min_score
        if max_score is not None:
            filters["quality_score_max"] = max_score
        if has_issues is not None:
            filters["has_issues"] = has_issues
        if issue is not None:
            filters["issue"] = issue
        if keyword is not None:
            filters["search"] = keyword

        export_count = min(total_matched, limit)
        _, utf8_filename = cleaned_data_export.build_export_filename(
            self._datasource_name, export_fmt
        )
        preview_md = cleaned_data_export.render_cleaned_markdown(
            preview_rows,
            datasource_name=self._datasource_name,
            total_matched=total_matched,
            filters=filters,
            include_original=include_original,
            template=export_template,
            fields=validated_fields,
            custom_template=custom_template,
        ).decode("utf-8")
        if len(preview_md) > 1200:
            preview_md = preview_md[:1200] + "\n\n…（预览已截断，完整内容请点击下载查看）"

        available_formats = [
            {"value": key, "label": meta[2]}
            for key, meta in cleaned_data_export.EXPORT_FORMAT_META.items()
        ]
        available_templates = [
            {"value": key, "label": label}
            for key, label in cleaned_data_export.EXPORT_TEMPLATE_META.items()
        ]
        format_label = cleaned_data_export.EXPORT_FORMAT_META[export_fmt][2]
        template_label = cleaned_data_export.EXPORT_TEMPLATE_META[export_template]
        artifact: dict[str, Any] = {
            "datasource_id": str(self._datasource_id),
            "datasource_name": self._datasource_name,
            "format": export_fmt,
            "format_label": format_label,
            "available_formats": available_formats,
            "template": export_template,
            "template_label": template_label,
            "available_templates": available_templates,
            "fields": validated_fields,
            "custom_template": custom_template,
            "matched_count": total_matched,
            "export_count": export_count,
            "truncated": total_matched > limit,
            "filters": filters,
            "include_original": include_original,
            "limit": limit,
            "filename": utf8_filename,
            "preview_md": preview_md,
        }
        summary = (
            f"已生成导出卡片（{format_label} · {template_label}）：命中 {total_matched} 条，"
            f"可导出 {export_count} 条"
        )
        return CopilotToolResult(
            summary=summary,
            data={
                "format": export_fmt,
                "template": export_template,
                "fields": validated_fields,
                "matched_count": total_matched,
                "export_count": export_count,
                "filename": utf8_filename,
                "filters": filters,
            },
            export_artifact=artifact,
        )

    async def _propose_batch_review(self, args: dict[str, Any]) -> CopilotToolResult:
        review_status = args.get("review_status")
        if review_status not in ("approved", "discarded"):
            return CopilotToolResult(
                summary="review_status 必须为 approved 或 discarded",
                data={"error": "invalid review_status"},
                is_error=True,
            )

        raw_ids = args.get("record_ids")
        filters: dict[str, Any] = {}
        for key in ("min_score", "max_score", "issue", "current_review_status", "search"):
            val = args.get(key)
            if val is not None and val != "":
                filters[key] = val

        review_note = _clip(str(args["review_note"]), 300) if args.get("review_note") else None
        reason = _clip(str(args.get("reason") or "根据清洗质量分析发起批量复核"), 240)

        if isinstance(raw_ids, list) and raw_ids:
            parsed_ids: list[uuid.UUID] = []
            for raw in raw_ids[:200]:
                try:
                    parsed_ids.append(uuid.UUID(str(raw)))
                except ValueError:
                    return CopilotToolResult(
                        summary=f"无效的 record_id：{raw}",
                        data={"error": "invalid UUID"},
                        is_error=True,
                    )
            rows_map = await cleaned_repo.get_by_ids(self._session, parsed_ids)
            valid_ids = [
                str(rid)
                for rid in parsed_ids
                if rid in rows_map and rows_map[rid].datasource_id == self._datasource_id
            ]
            if not valid_ids:
                return CopilotToolResult(
                    summary="未找到属于当前数据源的有效清洗记录",
                    data={"error": "no matching records"},
                    is_error=True,
                )
            matched_count = len(valid_ids)
            payload: dict[str, Any] = {
                "mode": "ids",
                "review_status": review_status,
                "record_ids": valid_ids,
                "review_note": review_note,
            }
        else:
            if not filters:
                return CopilotToolResult(
                    summary="禁止无条件全量批量审核，请至少指定 record_ids 或一项筛选条件",
                    data={"error": "record_ids or filters required"},
                    is_error=True,
                )
            _, pagination = await cleaned_repo.list_for_datasource(
                self._session,
                self._datasource_id,
                params=PaginationParams(page=1, limit=1),
                quality_score_min=filters.get("min_score"),
                quality_score_max=filters.get("max_score"),
                issue=filters.get("issue"),
                search=filters.get("search"),
                review_status=filters.get("current_review_status"),
            )
            matched_count = int(pagination.total)
            if matched_count <= 0:
                return CopilotToolResult(
                    summary="当前筛选条件未命中任何清洗记录",
                    data={"error": "no matching records", "filters": filters},
                    is_error=True,
                )
            payload = {
                "mode": "filter",
                "review_status": review_status,
                "filters": filters,
                "review_note": review_note,
            }

        action_word = "通过" if review_status == "approved" else "丢弃"
        card = {
            "action_id": str(uuid.uuid4()),
            "action_type": "batch_review_cleaned_data",
            "title": f"批量{action_word} {matched_count} 条清洗记录",
            "summary": reason,
            "status": "pending",
            "risk_level": "medium",
            "payload": payload,
            "preview": {
                "matched_count": matched_count,
                "datasource_name": self._datasource_name,
                "reason": reason,
            },
        }
        return CopilotToolResult(
            summary=f"已生成批量{action_word} {matched_count} 条记录的确认卡片（待确认）",
            data={"action_card": card},
            action_cards=(card,),
        )

    async def _propose_extract_qa_draft(self, args: dict[str, Any]) -> CopilotToolResult:
        raw_ids = args.get("record_ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            return CopilotToolResult(
                summary="record_ids 不能为空",
                data={"error": "record_ids required"},
                is_error=True,
            )

        parsed_ids: list[uuid.UUID] = []
        for raw in raw_ids[:20]:
            try:
                parsed_ids.append(uuid.UUID(str(raw)))
            except ValueError:
                return CopilotToolResult(
                    summary=f"无效的 record_id：{raw}",
                    data={"error": "invalid UUID"},
                    is_error=True,
                )

        rows_map = await cleaned_repo.get_by_ids(self._session, parsed_ids)
        items: list[dict[str, Any]] = []
        citations = []
        for rid in parsed_ids:
            row = rows_map.get(rid)
            if row is None or row.datasource_id != self._datasource_id:
                continue
            q = (row.user_message or "").strip()
            if not q:
                continue
            items.append(
                {
                    "record_id": str(row.id),
                    "query": q[:1000],
                    "gold_answer": (row.ai_response or "").strip()[:2000] or None,
                    "quality_score": row.quality_score,
                }
            )
            citations.append(_record_citation(row))

        if not items:
            return CopilotToolResult(
                summary="选中的记录中无可用作考题的有效对话",
                data={"error": "no valid records"},
                is_error=True,
            )

        available_datasets: list[dict[str, str]] = []
        if self._user_id is not None:
            ds_rows, _ = await qa_repo.list_datasets(
                self._session,
                user_id=self._user_id,
                keyword=None,
                params=PaginationParams(page=1, limit=10),
            )
            available_datasets = [{"id": str(d.id), "name": d.name} for d in ds_rows]

        dataset_id = str(args.get("dataset_id") or "").strip() or None
        new_dataset_name = (
            str(args.get("new_dataset_name") or "").strip() or f"数据清洗考题集 · {self._datasource_name}"
        )
        reason = _clip(str(args.get("reason") or "从高价值清洗对话提炼 RAG 评测考题草稿"), 240)
        card = {
            "action_id": str(uuid.uuid4()),
            "action_type": "extract_qa_draft_items",
            "title": f"提炼 {len(items)} 条对话为 QA 考题草稿",
            "summary": reason,
            "status": "pending",
            "risk_level": "low",
            "payload": {
                "dataset_id": dataset_id,
                "new_dataset_name": new_dataset_name,
                "items": items,
            },
            "preview": {
                "datasource_name": self._datasource_name,
                "item_count": len(items),
                "available_datasets": available_datasets,
                "reason": reason,
            },
        }
        return CopilotToolResult(
            summary=f"已生成提炼 {len(items)} 条 QA 考题草稿的确认卡片（待确认）",
            data={"action_card": card},
            citations=tuple(citations),
            action_cards=(card,),
        )


__all__ = ["CleaningToolAdapter"]
