"""评测结果缓存端口（Phase 6 Step 1B）：解耦业务服务与具体缓存存储（Redis / 内存桩）。"""
from __future__ import annotations

from typing import Any, Protocol


class EvalCachePort(Protocol):
    """评测请求级缓存抽象接口；实现需保证故障静默降级，不得阻断评测主流程。"""

    async def get(self, key: str) -> dict[str, Any] | None:
        ...

    async def set(self, key: str, value: dict[str, Any], *, ttl_seconds: int) -> None:
        ...


__all__ = ["EvalCachePort"]
