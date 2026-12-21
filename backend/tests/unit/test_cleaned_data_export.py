"""清洗结果多格式导出渲染器单元测试（md / csv / xlsx / jsonl）。"""
from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

from app.services.cleaned_data_export import (
    build_export_filename,
    format_filter_summary,
    render_cleaned_export,
)

pytestmark = pytest.mark.unit


def _sample_rows() -> list[SimpleNamespace]:
    return [
        SimpleNamespace(
            id=uuid.UUID("11111111-2222-3333-4444-555555555555"),
            quality_score=92.5,
            review_status="approved",
            issues=["pii_redacted"],
            user_message="=SUM(A1:A2) 退货运费谁承担？",
            ai_response="质量问题由商家承担，七天无理由由买家承担。",
            review_note="标准口径，适合作为考题",
            timestamp=datetime(2026, 12, 20, 10, 30, 0),
            original_user_message="13800000000 退货运费谁承担？",
            original_ai_response="质量问题由我们包。",
        ),
        SimpleNamespace(
            id=uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"),
            quality_score=None,
            review_status="pending",
            issues=[],
            user_message="发票怎么开？",
            ai_response="支持电子普票与专票。",
            review_note=None,
            timestamp=None,
            original_user_message=None,
            original_ai_response=None,
        ),
    ]


def test_build_export_filename_handles_chinese_and_ascii() -> None:
    ascii_name, utf8_name = build_export_filename("售后客服/对话库*", "md")
    assert ascii_name.endswith(".md")
    assert ascii_name.isascii()
    assert "cleaned-data-" in ascii_name
    assert "售后客服-对话库" in utf8_name
    assert utf8_name.endswith(".md")


def test_render_markdown_includes_metadata_filters_and_original() -> None:
    content, media_type, ascii_name, utf8_name = render_cleaned_export(
        _sample_rows(),
        export_format="md",
        datasource_name="售后库",
        total_matched=10,
        filters={"triage_zone": "green", "review_status": "approved", "search": "运费"},
        include_original=True,
    )
    text = content.decode("utf-8")
    assert media_type == "text/markdown; charset=utf-8"
    assert ascii_name.endswith(".md")
    assert utf8_name.endswith(".md")
    assert "# 数据清洗导出 · 售后库" in text
    assert "导出条数：2 / 命中总数 10" in text
    assert "截断提示" in text
    assert "三区：绿区（高质量）" in text
    assert "审核状态：已通过" in text
    assert "关键词：运费" in text
    assert "记录 #11111111" in text
    assert "清洗前原文（用户）" in text
    assert "标准口径，适合作为考题" in text


def test_render_markdown_empty_rows() -> None:
    content, _, _, _ = render_cleaned_export(
        [],
        export_format="md",
        datasource_name="空库",
        total_matched=0,
    )
    assert "暂无可导出的清洗记录" in content.decode("utf-8")


def test_render_csv_has_bom_and_formula_protection() -> None:
    content, media_type, _, _ = render_cleaned_export(
        _sample_rows(),
        export_format="csv",
        datasource_name="csv-demo",
        total_matched=2,
        include_original=True,
    )
    assert media_type == "text/csv; charset=utf-8"
    assert content.startswith(b"\xef\xbb\xbf")
    parsed = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
    assert parsed[0][:4] == ["记录ID", "质量分", "审核状态", "问题标签"]
    assert "原始用户消息" in parsed[0]
    assert parsed[1][4].startswith("'=SUM(A1:A2)")


def test_render_xlsx_round_trips_via_openpyxl() -> None:
    content, media_type, ascii_name, _ = render_cleaned_export(
        _sample_rows(),
        export_format="xlsx",
        datasource_name="Excel导出",
        total_matched=2,
        include_original=True,
    )
    assert "spreadsheetml.sheet" in media_type
    assert ascii_name.endswith(".xlsx")
    wb = load_workbook(io.BytesIO(content))
    ws = wb["清洗结果"]
    assert ws.cell(row=1, column=1).value == "记录ID"
    assert ws.cell(row=1, column=9).value == "原始用户消息"
    assert ws.cell(row=2, column=5).value.startswith("'=SUM(A1:A2)")
    assert ws.cell(row=3, column=2).value is None


def test_render_jsonl_outputs_valid_json_lines() -> None:
    content, media_type, _, _ = render_cleaned_export(
        _sample_rows(),
        export_format="jsonl",
        datasource_name="jsonl-demo",
        total_matched=2,
        include_original=True,
    )
    assert media_type == "application/x-ndjson; charset=utf-8"
    lines = [line for line in content.decode("utf-8").splitlines() if line.strip()]
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["id"] == "11111111-2222-3333-4444-555555555555"
    assert first["quality_score"] == 92.5
    assert first["original_user_message"] == "13800000000 退货运费谁承担？"


def test_render_export_rejects_unknown_format() -> None:
    with pytest.raises(ValueError, match="不支持的导出格式"):
        render_cleaned_export(
            [],
            export_format="pdf",  # type: ignore[arg-type]
            datasource_name="bad",
            total_matched=0,
        )


def test_format_filter_summary_variants() -> None:
    parts = format_filter_summary(
        {
            "quality_score_min": 50,
            "quality_score_max": 90,
            "has_issues": True,
            "issue": "duplicate",
        }
    )
    assert "质量分：50–90" in parts
    assert "仅含问题记录" in parts
    assert "问题标签：duplicate" in parts
