"""清洗结果多格式导出渲染器（纯函数，无 DB / FastAPI 依赖）。

支持格式：
- ``md``：结构化 Markdown 文档（适合人读、知识库导入、复核纪要）
- ``csv``：UTF-8 BOM CSV（Excel 双击中文不乱码，带公式注入转义）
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
from typing import Any, Literal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ExportFormat = Literal["md", "csv", "xlsx", "jsonl"]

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
) -> bytes:
    """渲染结构化 Markdown 文档。"""
    exported = len(rows)
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    filter_parts = format_filter_summary(filters)

    lines: list[str] = [
        f"# 数据清洗导出 · {datasource_name or '未命名数据源'}",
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

    for idx, row in enumerate(rows, start=1):
        rid = str(getattr(row, "id", "") or "")
        short_id = rid[:8] or str(idx)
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


def _table_headers(*, include_original: bool) -> list[str]:
    headers = [
        "记录ID",
        "质量分",
        "审核状态",
        "问题标签",
        "用户消息",
        "AI回复",
        "审核备注",
        "对话时间",
    ]
    if include_original:
        headers.extend(["原始用户消息", "原始AI回复"])
    return headers


def _row_values(row: Any, *, include_original: bool) -> list[Any]:
    score = getattr(row, "quality_score", None)
    values: list[Any] = [
        str(getattr(row, "id", "") or ""),
        round(float(score), 2) if isinstance(score, (int, float)) else "",
        str(getattr(row, "review_status", None) or "pending"),
        _row_issues_text(row),
        str(getattr(row, "user_message", "") or ""),
        str(getattr(row, "ai_response", "") or ""),
        str(getattr(row, "review_note", None) or ""),
        _format_dt(getattr(row, "timestamp", None)),
    ]
    if include_original:
        values.extend(
            [
                str(getattr(row, "original_user_message", None) or ""),
                str(getattr(row, "original_ai_response", None) or ""),
            ]
        )
    return values


def render_cleaned_csv(rows: Sequence[Any], *, include_original: bool = False) -> bytes:
    """渲染带 UTF-8 BOM 与公式注入防护的 CSV 字节流。"""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(_table_headers(include_original=include_original))
    for row in rows:
        vals = _row_values(row, include_original=include_original)
        writer.writerow([_safe_cell(v) if isinstance(v, str) else v for v in vals])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def render_cleaned_xlsx(
    rows: Sequence[Any],
    *,
    datasource_name: str,
    include_original: bool = False,
) -> bytes:
    """渲染带基础样式与自动列宽的 Excel 工作簿字节流。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "清洗结果"

    headers = _table_headers(include_original=include_original)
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

    for row in rows:
        raw_vals = _row_values(row, include_original=include_original)
        safe_vals = [_safe_cell(v) if isinstance(v, str) else v for v in raw_vals]
        ws.append(safe_vals)
        current_row = ws.max_row
        for col_idx in range(1, len(safe_vals) + 1):
            ws.cell(row=current_row, column=col_idx).alignment = wrap_align

    widths = [36, 10, 12, 24, 48, 56, 26, 20]
    if include_original:
        widths.extend([42, 48])
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width

    if datasource_name:
        wb.properties.title = f"清洗结果 - {datasource_name[:80]}"

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def render_cleaned_jsonl(rows: Sequence[Any], *, include_original: bool = False) -> bytes:
    """渲染 JSONL（每行一条 UTF-8 JSON 记录）。"""
    lines: list[str] = []
    for row in rows:
        score = getattr(row, "quality_score", None)
        item: dict[str, Any] = {
            "id": str(getattr(row, "id", "") or ""),
            "quality_score": round(float(score), 2) if isinstance(score, (int, float)) else None,
            "review_status": str(getattr(row, "review_status", None) or "pending"),
            "issues": list(getattr(row, "issues", None) or []),
            "user_message": str(getattr(row, "user_message", "") or ""),
            "ai_response": str(getattr(row, "ai_response", "") or ""),
            "review_note": getattr(row, "review_note", None),
            "timestamp": _format_dt(getattr(row, "timestamp", None)) or None,
        }
        if include_original:
            item["original_user_message"] = getattr(row, "original_user_message", None)
            item["original_ai_response"] = getattr(row, "original_ai_response", None)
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
) -> tuple[bytes, str, str, str]:
    """统一导出渲染入口，返回 ``(bytes, media_type, ascii_filename, utf8_filename)``。"""
    if export_format not in EXPORT_FORMAT_META:
        raise ValueError(f"不支持的导出格式：{export_format}")
    _, media_type, _ = EXPORT_FORMAT_META[export_format]
    ascii_name, utf8_name = build_export_filename(datasource_name, export_format)
    if export_format == "md":
        content = render_cleaned_markdown(
            rows,
            datasource_name=datasource_name,
            total_matched=total_matched,
            filters=filters,
            include_original=include_original,
        )
    elif export_format == "csv":
        content = render_cleaned_csv(rows, include_original=include_original)
    elif export_format == "xlsx":
        content = render_cleaned_xlsx(
            rows, datasource_name=datasource_name, include_original=include_original
        )
    else:
        content = render_cleaned_jsonl(rows, include_original=include_original)
    return content, media_type, ascii_name, utf8_name


__all__ = [
    "DEFAULT_EXPORT_LIMIT",
    "EXPORT_FORMAT_META",
    "ExportFormat",
    "MAX_EXPORT_LIMIT",
    "build_export_filename",
    "format_filter_summary",
    "render_cleaned_csv",
    "render_cleaned_export",
    "render_cleaned_jsonl",
    "render_cleaned_markdown",
    "render_cleaned_xlsx",
]
