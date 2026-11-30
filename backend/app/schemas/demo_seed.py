"""管理员一键演示数据 Seed / 重置 Schema（P1）。"""
from __future__ import annotations

import uuid

from app.schemas.base import BaseSchema


class DemoSeedRequest(BaseSchema):
    """触发演示数据初始化或重置重建。"""

    reset: bool = False


class DemoSeedResponse(BaseSchema):
    """演示数据初始化结果摘要。"""

    datasource_id: uuid.UUID
    datasource_name: str
    reset: bool
    dialogues: int
    analyses: int
    faqs: int
    reports: int


class DemoResetResponse(BaseSchema):
    """演示数据清空结果。"""

    datasource_id: uuid.UUID
    deleted: bool
