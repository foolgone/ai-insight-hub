"""Dashboard 聚合接口 DTO（P2-7）。"""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.task import TaskListItem


class DashboardCounts(BaseModel):
    datasources: int = 0
    tasks: int = 0
    knowledge: int = 0
    reports: int = 0


class DashboardTrendPoint(BaseModel):
    date: str = Field(..., description="YYYY-MM-DD")
    name: str = Field(..., description="MM-DD，用于前端折线图横轴")
    value: int = 0


class QualityDistributionItem(BaseModel):
    key: str = Field(..., description="excellent | good | fair | poor")
    name: str = Field(..., description="优秀 | 良好 | 合格 | 较差")
    value: int = 0


class DashboardSummaryResponse(BaseModel):
    counts: DashboardCounts
    quality_distribution: list[QualityDistributionItem]
    trend: list[DashboardTrendPoint]
    recent_tasks: list[TaskListItem]


__all__ = [
    "DashboardCounts",
    "DashboardSummaryResponse",
    "DashboardTrendPoint",
    "QualityDistributionItem",
]
