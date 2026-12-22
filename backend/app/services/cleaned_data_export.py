"""清洗结果多格式导出渲染器（纯函数，无 DB / FastAPI 依赖）。

支持格式：
- ``md``：结构化 Markdown 文档（支持 audit / rag_kb / qa_eval / custom 占位符模板）
- ``csv``：UTF-8 BOM CSV（Excel 双击中文不乱码，带公式注入转义与自定义列筛选）
- ``xlsx``：OpenPyXL Excel 工作簿（带表头样式、冻结首行、自动列宽与公式转义）
- ``jsonl``：每行一条 JSON 对象（方便 RAG 评测集 / 微调管线直接消费）
"""
from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.schemas.cleaned_data import ExportFormat, ExportTemplate

DEFAULT_EXPORT_LIMIT = 2000
MAX_EXPORT_LIMIT = 5000

EXPORT_FORMAT_META: dict[str, tuple[str, str, str]] = {
    "md": ("md", "text/markdown; charset=utf-8", "Markdown (.md)"),
    "csv": ("csv", "text/csv; charset=utf-8", "CSV (.csv)"),
    "xlsx": (
        "xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "Excel (.xlsx)",
    ),
    "jsonl": ("jsonl", "application/x-ndjson; charset=utf-8", "JSONL (.jsonl)"),
}

EXPORT_TEMPLATE_META: dict[str, str] = {
    "audit": "复核审计版（完整字段）",
    "rag_kb": "纯净知识库版（适合 RAG 切片）",
    "qa_eval": "评测集导入版（QA 格式）",
    "custom": "自定义模板",
}

ALLOWED_EXPORT_FIELDS: dict[str, tuple[str, int]] = {
    "id": ("记录ID", 36),
    "quality_score": ("质量分", 10),
    "review_status": ("审核状态", 12),
    "issues": ("问题标签", 24),
    "user_message": ("用户消息", 48),
    "ai_response": ("AI回复", 56),
    "review_note": ("审核备注", 26),
    "timestamp": ("对话时间", 20),
    "original_user_message": ("原始用户消息", 42),
    "original_ai_response": ("原始AI回复", 48),
}

_DEFAULT_AUDIT_FIELDS = (
    "id",
    "quality_score",
    "review_status",
    "issues",
    "user_message",
    "ai_response",
    "review_note",
    "timestamp",
)
_DEFAULT_RAG_KB_FIELDS = ("user_message", "ai_response")

ALLOWED_TEMPLATE_PLACEHOLDERS: tuple[str, ...] = (
    "index",
    "id",
    "short_id",
    "user_message",
    "ai_response",
    "quality_score",
    "review_status",
    "review_status_label",
    "issues",
    "review_note",
    "timestamp",
    "original_user_message",
    "original_ai_response",
)

_PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_INVALID_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]+')
_NON_ASCII = re.compile(r"[^\x20-\x7e]+")

_REVIEW_LABELS = {
    "pending": "待审核",
    "approved": "已通过",
    "discarded": "已丢弃",
}
_ZONE_LABELS = {
    "green": "绿区（高质量）",
    "gray": "灰区（待复核）",
    "red": "红区（异常/低分）",
}


def _safe_cell(value: Any) -> str:
    """防止 CSV / Excel 表格公式注入。"""
    text = "" if value is None else str(value)
    if text and text.startswith(_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def _format_dt(value: Any) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return "" if value is None else str(value)


def _format_score(value: Any) -> str:
    if isinstance(value, (int, float)):
        return f"{float(value):.1f}"
    return "未评分"


def _row_issues_text(row: Any) -> str:
    issues = list(getattr(row, "issues", None) or [])
    return ", ".join(str(item) for item in issues if item)


def _render_safe_template(tpl: str, ctx: Mapping[str, str]) -> str:
    """单遍正则占位符替换（严禁 eval / Jinja2 / str.format，防属性遍历与二次替换）。"""

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in ctx:
            return ctx[key]
        return match.group(0)

    return _PLACEHOLDER_RE.sub(_replace, tpl)


def normalize_export_fields(
    fields: Sequence[str] | None,
    *,
    template: ExportTemplate = "audit",
    include_original: bool = False,
) -> list[str]:
    """校验并返回有序去重的导出字段白名单列表。"""
    if fields:
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in fields:
            key = str(raw).strip()
            if not key:
                continue
            if key not in ALLOWED_EXPORT_FIELDS:
                allowed = ", ".join(ALLOWED_EXPORT_FIELDS.keys())
                raise ValueError(f"不支持的导出字段：{key}（可选：{allowed}）")
            if key not in seen:
                seen.add(key)
                cleaned.append(key)
        if cleaned:
            return cleaned

    base = list(_DEFAULT_RAG_KB_FIELDS if template == "rag_kb" else _DEFAULT_AUDIT_FIELDS)
    if include_original:
        for extra in ("original_user_message", "original_ai_response"):
            if extra not in base:
                base.append(extra)
    return base


def _row_field_value(row: Any, field: str, *, json_mode: bool = False) -> Any:
    if field == "id":
        return str(getattr(row, "id", "") or "")
    if field == "quality_score":
        score = getattr(row, "quality_score", None)
        if isinstance(score, (int, float)):
            return round(float(score), 2)
        return None if json_mode else ""
    if field == "review_status":
        return str(getattr(row, "review_status", None) or "pending")
    if field == "issues":
        if json_mode:
            return list(getattr(row, "issues", None) or [])
        return _row_issues_text(row)
    if field == "user_message":
        return str(getattr(row, "user_message", "") or "")
    if field == "ai_response":
        return str(getattr(row, "ai_response", "") or "")
    if field == "review_note":
        note = getattr(row, "review_note", None)
        return note if json_mode else str(note or "")
    if field == "timestamp":
        formatted = _format_dt(getattr(row, "timestamp", None))
        return (formatted or None) if json_mode else formatted
    if field == "original_user_message":
        orig = getattr(row, "original_user_message", None)
        return orig if json_mode else str(orig or "")
    if field == "original_ai_response":
        orig = getattr(row, "original_ai_response", None)
        return orig if json_mode else str(orig or "")
    return None if json_mode else ""


def _row_template_context(row: Any, idx: int) -> dict[str, str]:
    rid = str(getattr(row, "id", "") or "")
    rev_raw = str(getattr(row, "review_status", None) or "pending")
    return {
        "index": str(idx),
        "id": rid,
        "short_id": rid[:8] or str(idx),
        "user_message": str(getattr(row, "user_message", "") or "").strip(),
        "ai_response": str(getattr(row, "ai_response", "") or "").strip(),
        "quality_score": _format_score(getattr(row, "quality_score", None)),
        "review_status": rev_raw,
        "review_status_label": _REVIEW_LABELS.get(rev_raw, rev_raw),
        "issues": _row_issues_text(row) or "无",
        "review_note": str(getattr(row, "review_note", None) or "").strip(),
        "timestamp": _format_dt(getattr(row, "timestamp", None)),
        "original_user_message": str(getattr(row, "original_user_message", None) or "").strip(),
        "original_ai_response": str(getattr(row, "original_ai_response", None) or "").strip(),
    }


def _qa_eval_row_dict(row: Any, idx: int) -> dict[str, Any]:
    rid = str(getattr(row, "id", "") or "")
    short_id = rid[:8] or str(idx)
    issues = list(getattr(row, "issues", None) or [])
    return {
        "item_key": f"CLEAN-{short_id}",
        "query": str(getattr(row, "user_message", "") or "").strip(),
        "gold_answer": str(getattr(row, "ai_response", "") or "").strip(),
        "expected_behavior": "answer",
        "category": str(issues[0]) if issues else "",
        "source": "cleaned_export",
    }


def format_filter_summary(filters: Mapping[str, Any] | None) -> list[str]:
    """将筛选参数转换为可读中文摘要列表。"""
    if not filters:
        return []
    parts: list[str] = []
    zone = filters.get("triage_zone")
    if zone:
        parts.append(f"三区：{_ZONE_LABELS.get(str(zone), str(zone))}")
    review = filters.get("review_status")
    if review:
        parts.append(f"审核状态：{_REVIEW_LABELS.get(str(review), str(review))}")
    min_s = filters.get("quality_score_min")
    max_s = filters.get("quality_score_max")
    if min_s is not None and max_s is not None:
        parts.append(f"质量分：{min_s}–{max_s}")
    elif min_s is not None:
        parts.append(f"质量分 ≥ {min_s}")
    elif max_s is not None:
        parts.append(f"质量分 ≤ {max_s}")
    if filters.get("has_issues") is True:
        parts.append("仅含问题记录")
    elif filters.get("has_issues") is False:
        parts.append("仅无问题记录")
    if filters.get("issue"):
        parts.append(f"问题标签：{filters['issue']}")
    if filters.get("search"):
        parts.append(f"关键词：{filters['search']}")
    return parts


def build_export_filename(datasource_name: str, fmt: ExportFormat) -> tuple[str, str]:
    """返回 ``(ascii_filename, utf8_filename)``，用于 RFC 5987 Content-Disposition。"""
    ext = EXPORT_FORMAT_META[fmt][0]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    clean_utf8 = _INVALID_FILENAME_CHARS.sub("-", (datasource_name or "").strip()).strip("- .")
    clean_utf8 = clean_utf8[:40] or "cleaned-data"
    utf8_name = f"cleaned-data-{clean_utf8}-{stamp}.{ext}"

    ascii_base = _NON_ASCII.sub("-", clean_utf8).strip("- .")
    ascii_base = re.sub(r"-{2,}", "-", ascii_base)[:40].strip("-")
    if not ascii_base:
        ascii_name = f"cleaned-data-{stamp}.{ext}"
    else:
        ascii_name = f"cleaned-data-{ascii_base}-{stamp}.{ext}"
    return ascii_name, utf8_name


def _md_quote(text: str) -> str:
    stripped = (text or "").strip()
    if not stripped:
        return "_（空）_"
    return stripped


def render_cleaned_markdown(
    rows: Sequence[Any],
    *,
    datasource_name: str,
    total_matched: int,
    filters: Mapping[str, Any] | None = None,
    include_original: bool = False,
    template: ExportTemplate = "audit",
    fields: Sequence[str] | None = None,
    custom_template: str | None = None,
) -> bytes:
    """渲染结构化 Markdown 文档（支持预设模板、字段子集与安全占位符自定义模板）。"""
    title_name = datasource_name or "未命名数据源"
    tpl_text = (custom_template or "").strip()
    if tpl_text:
        if not rows:
            return f"# {title_name}\n\n当前筛选条件下暂无可导出的清洗记录。\n".encode("utf-8")
        rendered_blocks = [
            _render_safe_template(tpl_text, _row_template_context(row, idx))
            for idx, row in enumerate(rows, start=1)
        ]
        doc = f"# {title_name}\n\n" + "\n\n".join(rendered_blocks).rstrip() + "\n"
        return doc.encode("utf-8")

    if template == "rag_kb":
        if not rows:
            return f"# {title_name}\n\n当前筛选条件下暂无可导出的清洗记录。\n".encode("utf-8")
        kb_lines: list[str] = [f"# {title_name}", ""]
        for row in rows:
            q_txt = _md_quote(str(getattr(row, "user_message", "") or ""))
            a_txt = _md_quote(str(getattr(row, "ai_response", "") or ""))
            kb_lines.extend([f"## {q_txt}", "", a_txt, ""])
        return "\n".join(kb_lines).encode("utf-8")

    if template == "qa_eval":
        if not rows:
            return f"# 评测集导出 · {title_name}\n\n当前筛选条件下暂无可导出的清洗记录。\n".encode("utf-8")
        qa_lines: list[str] = [f"# 评测集导出 · {title_name}", ""]
        for idx, row in enumerate(rows, start=1):
            qa = _qa_eval_row_dict(row, idx)
            qa_lines.extend(
                [
                    f"## {idx}. [{qa['item_key']}] {_md_quote(str(qa['query']))}",
                    "",
                    f"**参考答案（Gold Answer）**：{_md_quote(str(qa['gold_answer']))}",
                    "",
                ]
            )
            if qa["category"]:
                qa_lines.extend([f"- 分类标签：{qa['category']}", ""])
            qa_lines.extend(["---", ""])
        return "\n".join(qa_lines).encode("utf-8")

    # audit 模式：保留完整元数据头；若显式传了 fields，则仅渲染选中的字段
    exported = len(rows)
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    filter_parts = format_filter_summary(filters)

    lines: list[str] = [
        f"# 数据清洗导出 · {title_name}",
        "",
        f"- 导出时间：{now_str}",
        f"- 导出条数：{exported} / 命中总数 {total_matched}",
    ]
    if total_matched > exported:
        lines.append(f"- 截断提示：已按质量分降序导出前 {exported} 条（上限 {exported} 条）")
    lines.append(f"- 筛选条件：{'；'.join(filter_parts) if filter_parts else '全部记录'}")
    if include_original:
        lines.append("- 包含字段：已包含清洗前原始文本对照")
    lines.extend(["", "---", ""])

    if not rows:
        lines.append("当前筛选条件下暂无可导出的清洗记录。")
        return ("\n".join(lines) + "\n").encode("utf-8")

    explicit_fields = (
        normalize_export_fields(fields, template=template, include_original=include_original)
        if fields
        else None
    )

    for idx, row in enumerate(rows, start=1):
        rid = str(getattr(row, "id", "") or "")
        short_id = rid[:8] or str(idx)
        if explicit_fields is not None:
            lines.extend([f"## {idx}. 记录 #{short_id}", ""])
            for key in explicit_fields:
                header = ALLOWED_EXPORT_FIELDS[key][0]
                val = _row_field_value(row, key, json_mode=False)
                if key == "quality_score":
                    val = _format_score(getattr(row, "quality_score", None))
                elif key == "review_status":
                    raw_rev = str(val or "pending")
                    val = _REVIEW_LABELS.get(raw_rev, raw_rev)
                lines.extend([f"**{header}**：{_md_quote(str(val or ''))}", ""])
            lines.extend(["---", ""])
            continue

        score_txt = _format_score(getattr(row, "quality_score", None))
        rev_raw = str(getattr(row, "review_status", None) or "pending")
        rev_txt = _REVIEW_LABELS.get(rev_raw, rev_raw)
        issues_txt = _row_issues_text(row) or "无"
        ts_txt = _format_dt(getattr(row, "timestamp", None))

        meta = f"质量分：{score_txt} · 审核状态：{rev_txt} · 问题标签：{issues_txt}"
        if ts_txt:
            meta += f" · 时间：{ts_txt}"

        lines.extend(
            [
                f"## {idx}. 记录 #{short_id}",
                "",
                f"> {meta}",
                "",
                f"**用户消息**：{_md_quote(str(getattr(row, 'user_message', '') or ''))}",
                "",
                f"**AI 回复**：{_md_quote(str(getattr(row, 'ai_response', '') or ''))}",
                "",
            ]
        )
        if include_original:
            orig_u = getattr(row, "original_user_message", None)
            orig_a = getattr(row, "original_ai_response", None)
            if orig_u or orig_a:
                lines.extend(
                    [
                        f"**清洗前原文（用户）**：{_md_quote(str(orig_u or ''))}",
                        "",
                        f"**清洗前原文（AI）**：{_md_quote(str(orig_a or ''))}",
                        "",
                    ]
                )
        note = str(getattr(row, "review_note", None) or "").strip()
        if note:
            lines.extend([f"**审核备注**：{note}", ""])
        lines.extend(["---", ""])

    return ("\n".join(lines)).encode("utf-8")


_QA_EVAL_HEADERS = ("item_key", "query", "gold_answer", "expected_behavior", "category", "source")
_QA_EVAL_WIDTHS = (20, 48, 56, 18, 22, 18)


def _tabular_spec(
    *,
    template: ExportTemplate,
    fields: Sequence[str] | None,
    include_original: bool,
) -> tuple[list[str], list[int], bool, list[str]]:
    if template == "qa_eval" and not fields:
        return list(_QA_EVAL_HEADERS), list(_QA_EVAL_WIDTHS), True, list(_QA_EVAL_HEADERS)
    selected = normalize_export_fields(fields, template=template, include_original=include_original)
    headers = [ALLOWED_EXPORT_FIELDS[k][0] for k in selected]
    widths = [ALLOWED_EXPORT_FIELDS[k][1] for k in selected]
    return headers, widths, False, selected


def render_cleaned_csv(
    rows: Sequence[Any],
    *,
    include_original: bool = False,
    template: ExportTemplate = "audit",
    fields: Sequence[str] | None = None,
) -> bytes:
    """渲染带 UTF-8 BOM 与公式注入防护的 CSV 字节流。"""
    headers, _, is_qa_eval, selected = _tabular_spec(
        template=template, fields=fields, include_original=include_original
    )
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(headers)
    for idx, row in enumerate(rows, start=1):
        if is_qa_eval:
            qa = _qa_eval_row_dict(row, idx)
            vals = [qa[k] for k in _QA_EVAL_HEADERS]
        else:
            vals = [_row_field_value(row, k, json_mode=False) for k in selected]
        writer.writerow([_safe_cell(v) if isinstance(v, str) else v for v in vals])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def render_cleaned_xlsx(
    rows: Sequence[Any],
    *,
    datasource_name: str,
    include_original: bool = False,
    template: ExportTemplate = "audit",
    fields: Sequence[str] | None = None,
) -> bytes:
    """渲染带基础样式与自动列宽的 Excel 工作簿字节流。"""
    headers, widths, is_qa_eval, selected = _tabular_spec(
        template=template, fields=fields, include_original=include_original
    )
    wb = Workbook()
    ws = wb.active
    ws.title = "清洗结果"

    ws.append(headers)
    header_fill = PatternFill(start_color="EEF2FF", end_color="EEF2FF", fill_type="solid")
    header_font = Font(bold=True, color="1E293B")
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", wrap_text=True)

    ws.freeze_panes = "A2"
    wrap_align = Alignment(vertical="top", wrap_text=True)

    for idx, row in enumerate(rows, start=1):
        if is_qa_eval:
            qa = _qa_eval_row_dict(row, idx)
            raw_vals = [qa[k] for k in _QA_EVAL_HEADERS]
        else:
            raw_vals = [_row_field_value(row, k, json_mode=False) for k in selected]
        safe_vals = [_safe_cell(v) if isinstance(v, str) else v for v in raw_vals]
        ws.append(safe_vals)
        current_row = ws.max_row
        for col_idx in range(1, len(safe_vals) + 1):
            ws.cell(row=current_row, column=col_idx).alignment = wrap_align

    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width

    if datasource_name:
        wb.properties.title = f"清洗结果 - {datasource_name[:80]}"

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def render_cleaned_jsonl(
    rows: Sequence[Any],
    *,
    include_original: bool = False,
    template: ExportTemplate = "audit",
    fields: Sequence[str] | None = None,
) -> bytes:
    """渲染 JSONL（每行一条 UTF-8 JSON 记录）。"""
    _, _, is_qa_eval, selected = _tabular_spec(
        template=template, fields=fields, include_original=include_original
    )
    lines: list[str] = []
    for idx, row in enumerate(rows, start=1):
        if is_qa_eval:
            item = _qa_eval_row_dict(row, idx)
        else:
            item = {k: _row_field_value(row, k, json_mode=True) for k in selected}
        lines.append(json.dumps(item, ensure_ascii=False))
    payload = "\n".join(lines) + ("\n" if lines else "")
    return payload.encode("utf-8")


def render_cleaned_export(
    rows: Sequence[Any],
    *,
    export_format: ExportFormat,
    datasource_name: str,
    total_matched: int,
    filters: Mapping[str, Any] | None = None,
    include_original: bool = False,
    template: ExportTemplate = "audit",
    fields: Sequence[str] | None = None,
    custom_template: str | None = None,
) -> tuple[bytes, str, str, str]:
    """统一导出渲染入口，返回 ``(bytes, media_type, ascii_filename, utf8_filename)``。"""
    if export_format not in EXPORT_FORMAT_META:
        raise ValueError(f"不支持的导出格式：{export_format}")
    if template not in EXPORT_TEMPLATE_META:
        raise ValueError(f"不支持的导出模板：{template}")

    tpl_text = (custom_template or "").strip() or None
    effective_template: ExportTemplate = "custom" if tpl_text else template
    if export_format == "md" and effective_template == "custom" and not tpl_text:
        raise ValueError("选择自定义 Markdown 模板时，custom_template 不能为空")
    if fields:
        normalize_export_fields(
            fields, template=effective_template, include_original=include_original
        )

    _, media_type, _ = EXPORT_FORMAT_META[export_format]
    ascii_name, utf8_name = build_export_filename(datasource_name, export_format)
    if export_format == "md":
        content = render_cleaned_markdown(
            rows,
            datasource_name=datasource_name,
            total_matched=total_matched,
            filters=filters,
            include_original=include_original,
            template=effective_template,
            fields=fields,
            custom_template=tpl_text,
        )
    elif export_format == "csv":
        content = render_cleaned_csv(
            rows,
            include_original=include_original,
            template=effective_template,
            fields=fields,
        )
    elif export_format == "xlsx":
        content = render_cleaned_xlsx(
            rows,
            datasource_name=datasource_name,
            include_original=include_original,
            template=effective_template,
            fields=fields,
        )
    else:
        content = render_cleaned_jsonl(
            rows,
            include_original=include_original,
            template=effective_template,
            fields=fields,
        )
    return content, media_type, ascii_name, utf8_name


__all__ = [
    "ALLOWED_EXPORT_FIELDS",
    "ALLOWED_TEMPLATE_PLACEHOLDERS",
    "DEFAULT_EXPORT_LIMIT",
    "EXPORT_FORMAT_META",
    "EXPORT_TEMPLATE_META",
    "ExportFormat",
    "ExportTemplate",
    "MAX_EXPORT_LIMIT",
    "build_export_filename",
    "format_filter_summary",
    "normalize_export_fields",
    "render_cleaned_csv",
    "render_cleaned_export",
    "render_cleaned_jsonl",
    "render_cleaned_markdown",
    "render_cleaned_xlsx",
]
