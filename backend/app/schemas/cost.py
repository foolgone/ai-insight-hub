"""LLM 成本与 Token 用量可观测 DTO（P2-4）。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class LlmDailyUsage(BaseModel):
    date: str
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    total_cost: float = 0.0


class LlmModelUsage(BaseModel):
    service: str
    model: str
    calls: int = 0
    total_tokens: int = 0
    total_cost: float = 0.0


class LlmKeySourceBreakdown(BaseModel):
    server_calls: int = 0
    server_cost: float = 0.0
    user_calls: int = 0
    user_cost: float = 0.0


class LlmCostSummary(BaseModel):
    days: int
    total_calls: int = 0
    success_calls: int = 0
    failed_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    total_cost: float = 0.0
    daily_limit: float = 0.0
    today_cost: float = 0.0
    monthly_limit: float = 0.0
    month_cost: float = 0.0
    monthly_ratio: float = 0.0
    budget_status: str = "ok"
    pricing_version: str = ""
    pricing_configured: bool = False
    key_source: LlmKeySourceBreakdown = Field(default_factory=LlmKeySourceBreakdown)
    daily: list[LlmDailyUsage] = Field(default_factory=list)
    by_model: list[LlmModelUsage] = Field(default_factory=list)


__all__ = [
    "LlmCostSummary",
    "LlmDailyUsage",
    "LlmKeySourceBreakdown",
    "LlmModelUsage",
]
