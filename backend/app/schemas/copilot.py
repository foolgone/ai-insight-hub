"""平台可配置交互式 Copilot Schemas（Phase 5A）。"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.schemas.base import BaseSchema, ORMSchema

ScopeType = Literal["cleaning_datasource", "rag_run"]
ModuleKey = Literal["cleaning", "rag_evaluation"]
CopilotMode = Literal["readonly", "hitl_draft"]
CitationKind = Literal["cleaned_record", "rag_case"]
CopilotActionType = Literal[
    "rerun_badcases",
    "add_qa_draft_items",
    "record_knowledge_gap",
    "batch_review_cleaned_data",
    "extract_qa_draft_items",
]
CopilotActionStatus = Literal["pending", "executed", "cancelled", "failed"]
CopilotActionRisk = Literal["low", "medium"]


class CopilotModuleConfig(BaseSchema):
    """单个业务模块的助手配置。"""

    enabled: bool = True
    mode: CopilotMode = "readonly"
    allow_playground_probe: bool = True
    custom_instructions: str = Field(default="", max_length=1500)
    quick_prompts: list[str] = Field(default_factory=list, max_length=8)


class CopilotConfigOut(BaseSchema):
    """用户级 Copilot 配置输出。"""

    cleaning: CopilotModuleConfig
    rag_evaluation: CopilotModuleConfig
    sample_limit: int = Field(default=20, ge=5, le=50)
    max_steps: int = Field(default=6, ge=1, le=10)


class CopilotConfigIn(BaseSchema):
    """更新用户级 Copilot 配置入参（局部更新时省略项沿用当前值或默认）。"""

    cleaning: CopilotModuleConfig | None = None
    rag_evaluation: CopilotModuleConfig | None = None
    sample_limit: int | None = Field(default=None, ge=5, le=50)
    max_steps: int | None = Field(default=None, ge=1, le=10)


class CopilotCitation(BaseSchema):
    """回答内可点击证据锚点。"""

    kind: CitationKind
    id: str
    label: str
    meta: dict[str, Any] = Field(default_factory=dict)


class CopilotToolTrace(BaseSchema):
    """工具调用过程摘要（用于可折叠过程条展示）。"""

    name: str
    label: str
    status: Literal["ok", "error"]
    summary: str
    duration_ms: int = 0


class CopilotMessageOut(ORMSchema):
    """持久化会话消息输出。"""

    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    action_cards: list[dict[str, Any]] = Field(default_factory=list)
    token_usage: dict[str, Any] = Field(default_factory=dict)
    model: str | None = None
    created_at: datetime


class CopilotSessionOut(BaseSchema):
    """按业务对象拉取的 Copilot 会话视图。"""

    session_id: uuid.UUID | None = None
    scope_type: ScopeType
    scope_id: uuid.UUID
    module_key: ModuleKey
    enabled: bool = True
    mode: CopilotMode = "readonly"
    allow_playground_probe: bool = True
    sample_limit: int = 20
    max_steps: int = 6
    context_summary: dict[str, Any] = Field(default_factory=dict)
    quick_prompts: list[str] = Field(default_factory=list)
    messages: list[CopilotMessageOut] = Field(default_factory=list)


class CopilotActionCard(BaseSchema):
    """HITL 人工确认动作卡片。"""

    action_id: str
    action_type: CopilotActionType
    title: str
    summary: str
    status: CopilotActionStatus = "pending"
    risk_level: CopilotActionRisk = "low"
    payload: dict[str, Any] = Field(default_factory=dict)
    preview: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None
    error_message: str | None = None
    executed_at: str | None = None


class CopilotActionConfirmIn(BaseSchema):
    """确认执行 HITL 动作卡片入参，允许用户在卡片内微调参数后再执行。"""

    payload_override: dict[str, Any] | None = None


class CopilotActionCardOut(CopilotActionCard):
    """确认或取消 HITL 动作卡片后的返回视图。"""


class CopilotMessageIn(BaseSchema):
    """发起多轮对话入参。"""

    content: str = Field(min_length=1, max_length=4000)
    compare_run_id: uuid.UUID | None = None
    mode: CopilotMode | None = None
    allow_playground_probe: bool | None = None
    sample_limit: int | None = Field(default=None, ge=5, le=50)
    max_steps: int | None = Field(default=None, ge=1, le=10)


__all__ = [
    "CitationKind",
    "CopilotActionCard",
    "CopilotActionCardOut",
    "CopilotActionConfirmIn",
    "CopilotActionRisk",
    "CopilotActionStatus",
    "CopilotActionType",
    "CopilotCitation",
    "CopilotConfigIn",
    "CopilotConfigOut",
    "CopilotMessageIn",
    "CopilotMessageOut",
    "CopilotMode",
    "CopilotModuleConfig",
    "CopilotSessionOut",
    "CopilotToolTrace",
    "ModuleKey",
    "ScopeType",
]
