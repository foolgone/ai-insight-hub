"""任务状态变更事件通道（P2-4：Redis Pub/Sub 驱动 SSE，异常时优雅回退轮询）。"""
from __future__ import annotations

import asyncio
from typing import Any

from loguru import logger
from redis.asyncio import Redis

from app.core.config import settings
from app.core.redis import get_redis

TASK_EVENTS_CHANNEL = "tasks:events"


async def publish_task_event(task_id: str | None = None) -> None:
    """广播任务状态变更信号（best-effort：Redis 不可用时不阻塞业务写路径）。"""
    try:
        await get_redis().publish(TASK_EVENTS_CHANNEL, task_id or "1")
    except Exception as exc:  # noqa: BLE001
        logger.debug("publish_task_event skipped: {}", exc)


async def open_task_event_pubsub() -> tuple[Redis, Any] | None:
    """为单个 SSE 连接建立独立 Redis Pub/Sub 订阅；失败返回 None 回退轮询。"""
    client: Redis | None = None
    pubsub: Any = None
    try:
        client = Redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=1.0,
        )
        pubsub = client.pubsub()
        await asyncio.wait_for(pubsub.subscribe(TASK_EVENTS_CHANNEL), timeout=1.0)
        return client, pubsub
    except Exception as exc:  # noqa: BLE001
        logger.debug("open_task_event_pubsub fallback to polling: {}", exc)
        await close_task_event_pubsub(client, pubsub)
        return None


async def wait_for_task_event(pubsub: Any, timeout: float) -> bool:
    """阻塞等待下一条任务事件（最多 ``timeout`` 秒）；收到消息返回 True。"""
    msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=timeout)
    return bool(msg and msg.get("type") == "message")


async def close_task_event_pubsub(client: Redis | None, pubsub: Any | None) -> None:
    if pubsub is not None:
        try:
            await asyncio.wait_for(pubsub.aclose(), timeout=1.0)
        except Exception:  # noqa: BLE001
            pass
    if client is not None:
        try:
            await asyncio.wait_for(client.aclose(), timeout=1.0)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass


__all__ = [
    "TASK_EVENTS_CHANNEL",
    "close_task_event_pubsub",
    "open_task_event_pubsub",
    "publish_task_event",
    "wait_for_task_event",
]
