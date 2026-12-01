"""平台内置 pgvector 知识库 RAG 适配器单元测试（路线 B-3）。"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import AIInsightHubException
from app.ports.rag import RAGPort
from app.services import rag_evaluation_service
from app.services.rag import SUPPORTED_ADAPTERS, build_adapter
from app.services.rag.knowledge_base import KnowledgeBaseRAGAdapter, NO_MATCH_ANSWER


def _make_user(role: str = "user") -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        role=role,
    )


def test_build_adapter_supports_knowledge_base():
    assert "knowledge_base" in SUPPORTED_ADAPTERS
    adapter = build_adapter("knowledge_base")
    assert isinstance(adapter, KnowledgeBaseRAGAdapter)
    assert isinstance(adapter, RAGPort)
    assert adapter.name == "knowledge_base"


@pytest.mark.asyncio
async def test_knowledge_base_adapter_health_check():
    adapter = build_adapter("knowledge_base")
    assert await adapter.health_check() is True
    await adapter.aclose()


@pytest.mark.asyncio
async def test_knowledge_base_adapter_retrieve_and_query(monkeypatch):
    user = _make_user()
    ds_id = uuid.uuid4()
    ds = SimpleNamespace(
        id=ds_id,
        tenant_id=user.tenant_id,
        user_id=user.id,
        deleted_at=None,
    )
    faq1 = SimpleNamespace(
        id=uuid.uuid4(),
        question="如何申请退款？",
        answer="在订单详情点击申请退款，1-3个工作日原路退回。",
        category="售后",
    )
    faq2 = SimpleNamespace(
        id=uuid.uuid4(),
        question="退货运费谁承担？",
        answer="质量问题由商家承担运费。",
        category="售后",
    )

    session = AsyncMock()
    session.get.return_value = ds

    monkeypatch.setattr(
        "app.services.rag.knowledge_base.embedding_service.encode_texts",
        AsyncMock(return_value=[[0.1, 0.2, 0.3]]),
    )
    monkeypatch.setattr(
        "app.services.rag.knowledge_base.knowledge_repo.search",
        AsyncMock(return_value=[(faq1, 0.91), (faq2, 0.72)]),
    )

    adapter = build_adapter("knowledge_base")
    assert isinstance(adapter, KnowledgeBaseRAGAdapter)
    adapter.bind_context(session=session, user=user)

    retrieved = await adapter.retrieve("我想退款", config={"datasource_id": str(ds_id), "top_k": 3})
    assert retrieved.mode == "retrieve"
    assert retrieved.context_source == "hybrid_search"
    assert len(retrieved.contexts) == 2
    assert retrieved.contexts[0].document_id == str(faq1.id)
    assert retrieved.contexts[0].score == 0.91
    assert retrieved.retrieval_config["datasource_id"] == str(ds_id)
    assert retrieved.retrieval_config["hybrid_vector"] is True

    queried = await adapter.query("我想退款", config={"datasource_id": str(ds_id), "top_k": 3})
    assert queried.mode == "query"
    assert queried.context_source == "agent_chat"
    assert queried.answer is not None
    assert "原路退回" in queried.answer
    assert queried.model_config["engine"] == "platform_pgvector_kb"


@pytest.mark.asyncio
async def test_knowledge_base_adapter_empty_hits_and_embedding_fallback(monkeypatch):
    user = _make_user()
    ds_id = uuid.uuid4()
    session = AsyncMock()
    session.scalar.return_value = ds_id

    monkeypatch.setattr(
        "app.services.rag.knowledge_base.embedding_service.encode_texts",
        AsyncMock(side_effect=RuntimeError("model not loaded")),
    )
    monkeypatch.setattr(
        "app.services.rag.knowledge_base.knowledge_repo.search",
        AsyncMock(return_value=[]),
    )

    adapter = build_adapter("knowledge_base")
    assert isinstance(adapter, KnowledgeBaseRAGAdapter)
    adapter.bind_context(session=session, user=user)
    queried = await adapter.query("不存在的问题")
    assert queried.contexts == ()
    assert queried.answer == NO_MATCH_ANSWER
    assert queried.retrieval_config["hybrid_vector"] is False


@pytest.mark.asyncio
async def test_knowledge_base_adapter_requires_context():
    adapter = build_adapter("knowledge_base")
    with pytest.raises(AIInsightHubException) as exc:
        await adapter.retrieve("退款")
    assert exc.value.status_code == 400


def test_build_retrieval_config_includes_datasource_id_for_knowledge_base():
    ds_id = uuid.uuid4()
    cfg = rag_evaluation_service.build_retrieval_config(
        adapter="knowledge_base",
        top_k=5,
        precision_mode="at_k",
        split="test",
        datasource_id=ds_id,
    )
    assert cfg["datasource_id"] == str(ds_id)
    assert cfg["top_k"] == 5
