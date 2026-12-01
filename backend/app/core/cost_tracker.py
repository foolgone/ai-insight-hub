"""成本计算基础（B-306；纯定价与拆分，不依赖 ORM / 业务层）。

- 成本 = (输入 token × P_IN + 输出 token × P_OUT) / 1_000_000，单价只来自配置；
- ``llm_calls`` 持久化与聚合位于 ``app/repositories/cost_tracker.py``。
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from loguru import logger

from app.core.config import settings
from app.core.llm import LLMUsage

_TOKEN_SCALE = Decimal(1_000_000)
_COST_QUANT = Decimal("0.00000001")
_DEFAULT_SERVICE = "deepseek"

_price_warning_emitted = False


@dataclass(frozen=True)
class CostBreakdown:
    """单次调用的成本拆分。"""

    input_cost: Decimal
    output_cost: Decimal
    total_cost: Decimal


def compute_cost(
    usage: LLMUsage,
    *,
    price_input: float | Decimal | None = None,
    price_output: float | Decimal | None = None,
) -> CostBreakdown:
    """按配置单价计算成本；单价为 0 时首次调用告警（D-09）。"""
    global _price_warning_emitted

    raw_in = settings.LLM_PRICE_INPUT_PER_MTOK if price_input is None else price_input
    raw_out = settings.LLM_PRICE_OUTPUT_PER_MTOK if price_output is None else price_output
    p_in = Decimal(str(raw_in))
    p_out = Decimal(str(raw_out))

    if (p_in <= 0 or p_out <= 0) and not _price_warning_emitted:
        logger.warning(
            "LLM_PRICE_INPUT_PER_MTOK / LLM_PRICE_OUTPUT_PER_MTOK 未配置（0.0），"
            "成本将恒为 0；请按官方定价填写 .env（D-09）"
        )
        _price_warning_emitted = True

    input_cost = (Decimal(usage.input_tokens) * p_in / _TOKEN_SCALE).quantize(_COST_QUANT)
    output_cost = (Decimal(usage.output_tokens) * p_out / _TOKEN_SCALE).quantize(_COST_QUANT)
    return CostBreakdown(
        input_cost=input_cost,
        output_cost=output_cost,
        total_cost=(input_cost + output_cost).quantize(_COST_QUANT),
    )


__all__ = ["CostBreakdown", "compute_cost"]
