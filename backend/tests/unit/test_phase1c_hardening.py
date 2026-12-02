"""Phase 1-C（P1-11 & P1-12）AI 成本护栏与模型选择单元测试。"""
from __future__ import annotations

import pytest

from app.agents.degradation_manager import DegradationManager
from app.core.config import settings
from app.core.degradation import DegradationLevel
from app.utils.retry_guard import CostAwareRetryGuard, CostLimitExceededError


def test_p1_11_retry_guard_charges_fallback_tokens_when_exc_lacks_usage():
    guard = CostAwareRetryGuard(max_extra_tokens=2500, fallback_tokens_per_retry=1000)
    guard.before_retry(RuntimeError("network timeout"))
    assert guard.used_tokens == 1000
    guard.before_retry(RuntimeError("network timeout"))
    assert guard.used_tokens == 2000
    with pytest.raises(CostLimitExceededError):
        guard.before_retry(RuntimeError("network timeout"))


def test_p1_12_degradation_manager_preserves_custom_agent_model(monkeypatch):
    monkeypatch.setattr(settings, "DEGRADED_LLM_MODEL", "deepseek-cheap")
    monkeypatch.setattr(settings, "DEFAULT_LLM_MODEL", "deepseek-flash")

    # 正常状态：保留 Agent 自定义模型，不被 DEFAULT_LLM_MODEL 覆盖
    assert (
        DegradationManager.model_for_level(
            DegradationLevel.NORMAL, preferred_model="deepseek-custom-pro"
        )
        == "deepseek-custom-pro"
    )
    # 未传自定义模型时回退 DEFAULT_LLM_MODEL
    assert DegradationManager.model_for_level(DegradationLevel.NORMAL) == "deepseek-flash"
    # 降级状态：切换到降级模型
    assert (
        DegradationManager.model_for_level(
            DegradationLevel.DEGRADED, preferred_model="deepseek-custom-pro"
        )
        == "deepseek-cheap"
    )
