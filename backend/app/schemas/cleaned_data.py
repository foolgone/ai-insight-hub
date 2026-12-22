"""清洗结果与人工复核 Schemas（API 设计 §6.3 / §6.4 + 清洗人工工作台）。"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.base import ORMSchema

ReviewStatus = Literal["pending", "approved", "discarded"]
TriageZone = Literal["green", "gray", "red"]
ExportFormat = Literal["md", "csv", "xlsx", "jsonl"]
ExportTemplate = Literal["audit", "rag_kb", "qa_eval", "custom"]


class CleanedDataItem(ORMSchema):
    """清洗结果列表项（含 ``id`` 与人工复核状态）。"""

    id: uuid.UUID
    raw_data_id: uuid.UUID | None = None
    dialogue_id: uuid.UUID
    source_order: int | None = None
    timestamp: datetime | None = None
    user_message: str
    ai_response: str
    original_user_message: str | None = None
    original_ai_response: str | None = None
    quality_score: float | None = None
    issues: list[str] | None = None
    review_status: ReviewStatus = "pending"
    reviewed_at: datetime | None = None
    review_note: str | None = None
    # ORM 属性为 metadata_（metadata 是 SQLAlchemy 保留名），响应字段仍为 metadata
    metadata: dict[str, Any] | None = Field(default=None, alias="metadata_")


class CleanedDataDetail(CleanedDataItem):
    """清洗结果详情（附 Agent 执行信息）。"""

    datasource_id: uuid.UUID
    agent_version: str | None = None
    processing_duration: float | None = None
    token_usage: dict[str, Any] | None = None
    created_at: datetime | None = None


class CleanedDataReviewUpdate(BaseModel):
    """清洗人工工作台单条改写与质量复核请求。"""

    user_message: str | None = None
    ai_response: str | None = None
    quality_score: float | None = Field(default=None, ge=0, le=100)
    review_status: ReviewStatus | None = None
    review_note: str | None = Field(default=None, max_length=1000)
    issues: list[str] | None = None


class CleanedDataBatchReviewRequest(BaseModel):
    """批量通过 / 丢弃脏数据请求。"""

    ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    review_status: ReviewStatus
    review_note: str | None = Field(default=None, max_length=1000)


class CleanedDataBatchReviewResponse(BaseModel):
    updated_count: int
    review_status: ReviewStatus


class CleanedDataBatchReviewByFilterRequest(BaseModel):
    """按当前筛选条件一键批量通过 / 丢弃清洗结果（支持跨页大批量处理）。"""

    review_status: ReviewStatus
    review_note: str | None = Field(default=None, max_length=1000)
    quality_score_min: float | None = Field(default=None, ge=0, le=100)
    quality_score_max: float | None = Field(default=None, ge=0, le=100)
    has_issues: bool | None = None
    issue: str | None = Field(default=None, max_length=64)
    search: str | None = Field(default=None, max_length=200)
    triage_zone: TriageZone | None = None
    current_review_status: ReviewStatus | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None


class CleanedDataTriageCounts(BaseModel):
    green: int = 0
    gray: int = 0
    red: int = 0


class CleanedDataReviewSummary(BaseModel):
    """清洗人工筛选进度与三区分流统计（绿区建议通过 / 灰区重点复核 / 红区建议丢弃）。"""

    total: int = 0
    pending: int = 0
    approved: int = 0
    discarded: int = 0
    triage: CleanedDataTriageCounts = Field(default_factory=CleanedDataTriageCounts)
    triage_pending: CleanedDataTriageCounts = Field(default_factory=CleanedDataTriageCounts)


class DatasourceColumnsResponse(BaseModel):
    """数据源最新结构化文件的表头探测与推荐列映射。"""

    filename: str | None = None
    format: str | None = None
    columns: list[str] = Field(default_factory=list)
    suggested_mapping: dict[str, str] = Field(default_factory=dict)
    sample_rows: list[dict[str, Any]] = Field(default_factory=list)
    total_rows: int = 0
    structured: bool = False


class CleanedDataExportRequest(BaseModel):
    """清洗结果自定义多格式导出请求体（支持预设模板、字段白名单与安全占位符模板）。"""

    format: ExportFormat = "md"
    template: ExportTemplate = "audit"
    fields: list[str] | None = None
    custom_template: str | None = Field(default=None, max_length=2000)
    quality_score_min: float | None = Field(default=None, ge=0, le=100)
    quality_score_max: float | None = Field(default=None, ge=0, le=100)
    has_issues: bool | None = None
    issue: str | None = Field(default=None, max_length=64)
    search: str | None = Field(default=None, max_length=200)
    triage_zone: TriageZone | None = None
    review_status: ReviewStatus | None = None
    include_original: bool = False
    limit: int = Field(default=2000, ge=1, le=5000)


__all__ = [
    "CleanedDataBatchReviewByFilterRequest",
    "CleanedDataBatchReviewRequest",
    "CleanedDataBatchReviewResponse",
    "CleanedDataDetail",
    "CleanedDataExportRequest",
    "CleanedDataItem",
    "CleanedDataReviewSummary",
    "CleanedDataReviewUpdate",
    "CleanedDataTriageCounts",
    "DatasourceColumnsResponse",
    "ExportFormat",
    "ExportTemplate",
    "ReviewStatus",
    "TriageZone",
]
