"""P2-4 媒体切片取消检查 + SSE Redis Pub/Sub 与 Token 复检单元测试。"""
from __future__ import annotations

import pathlib
import time
from unittest.mock import AsyncMock, patch

import pytest

from app.api.v1 import tasks as tasks_api
from app.core import task_events
from app.ports.asr import AsrConfig, MediaCancelledError
from app.services import media_service


@pytest.mark.asyncio
async def test_transcribe_track_aborts_before_next_chunk_when_cancelled(
    tmp_path: pathlib.Path,
) -> None:
    c1 = tmp_path / "c1.mp3"
    c2 = tmp_path / "c2.mp3"
    c1.write_bytes(b"1")
    c2.write_bytes(b"2")

    calls = 0

    async def fake_transcribe_file(path: pathlib.Path, config: AsrConfig, *, offset: float = 0.0):
        nonlocal calls
        calls += 1
        return media_service.AsrResult(
            text="first",
            segments=[media_service.AsrSegment(start=0.0, end=1.0, text="first")],
            language="zh",
            duration=1.0,
            cost_estimate=0.001,
        )

    # 第 1 片允许执行，第 2 片前取消
    cancel_checks = iter([False, True])

    async def should_cancel() -> bool:
        return next(cancel_checks)

    cfg = AsrConfig(base_url="https://asr.example.com/v1", api_key="sk-12345678", model="whisper-1")
    with (
        patch.object(
            media_service,
            "chunk_audio",
            AsyncMock(return_value=[(c1, 0.0), (c2, 60.0)]),
        ),
        patch.object(media_service, "_transcribe_file", side_effect=fake_transcribe_file),
    ):
        with pytest.raises(MediaCancelledError):
            await media_service._transcribe_track(
                tmp_path / "mono.mp3",
                cfg,
                speaker=None,
                progress=None,
                should_cancel=should_cancel,
            )

    assert calls == 1


@pytest.mark.asyncio
async def test_sse_token_still_valid_rejects_expired_and_blacklisted() -> None:
    future_exp = int(time.time()) + 300
    expired_exp = int(time.time()) - 10

    assert await tasks_api._token_still_valid({"jti": "j1", "exp": expired_exp}) is False

    with patch.object(tasks_api, "is_token_blacklisted", AsyncMock(return_value=True)):
        assert await tasks_api._token_still_valid({"jti": "j2", "exp": future_exp}) is False

    with patch.object(tasks_api, "is_token_blacklisted", AsyncMock(return_value=False)):
        assert await tasks_api._token_still_valid({"jti": "j3", "exp": future_exp}) is True


@pytest.mark.asyncio
async def test_publish_task_event_swallows_redis_errors() -> None:
    class _BrokenRedis:
        async def publish(self, channel: str, message: str) -> None:
            raise RuntimeError("redis down")

    with patch.object(task_events, "get_redis", return_value=_BrokenRedis()):
        await task_events.publish_task_event("task-123")
