"""手工 FAQ 嵌入超时降级单测（P1）。"""
from __future__ import annotations

import asyncio

import pytest

from app.services import knowledge_service


async def test_try_embed_returns_none_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow_encode(_texts: list[str]) -> list[list[float]]:
        await asyncio.sleep(0.5)
        return [[0.1, 0.2]]

    monkeypatch.setattr(knowledge_service, "FAQ_EMBED_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(knowledge_service.embedding_service, "encode_texts", slow_encode)

    result = await knowledge_service._try_embed("退款多久到账？")
    assert result is None


async def test_try_embed_returns_vector_within_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fast_encode(_texts: list[str]) -> list[list[float]]:
        return [[0.5, 0.5]]

    monkeypatch.setattr(knowledge_service, "FAQ_EMBED_TIMEOUT_SECONDS", 1.0)
    monkeypatch.setattr(knowledge_service.embedding_service, "encode_texts", fast_encode)

    result = await knowledge_service._try_embed("退款多久到账？")
    assert result == [0.5, 0.5]
