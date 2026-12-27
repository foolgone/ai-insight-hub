"""统一 UTC 无时区时间辅助（与数据库 DateTime 列口径一致）。"""
from __future__ import annotations

from datetime import datetime, timezone


def now_utc_naive() -> datetime:
    """返回当前 UTC 无时区 ``datetime``，替代散落的 24 处本地 ``_now_naive`` 实现。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


__all__ = ["now_utc_naive"]
