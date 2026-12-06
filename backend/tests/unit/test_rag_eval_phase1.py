"""RAG 评测 Phase 1 调参与端到端联合评估单测（无需数据库）。"""
from __future__ import annotations

import types
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.schemas.rag_evaluation import RagEvaluationCreate
from app.services.rag.knowledge_base import NO_MATCH_ANSWER, KnowledgeBaseRAGAdapter
from app.services.rag_evaluation_service import build_retrieval_config

pytestmark = pytest.mark.unit


def test_query_mode_with_include_retrieval_metrics() -> None:
    payload = RagEvaluationCreate(
        dataset_version_id=uuid.uuid4(),
        execution_mode="query",
        include_retrieval_metrics=True,
        precision_mode="ap",
        retrieval_mode="vector",
        hybrid_alpha=0.8,
        score_threshold=0.35,
        synthesis_mode="llm",
        temperature=0.2,
        prompt_template="concise_cs",
        category="退款政策",
    )

    assert payload.judge_metrics == [
        "faithfulness",
        "answer_correctness",
        "answer_relevancy",
    ]
    assert payload.metrics == [
        "hit_rate",
        "mrr",
        "context_recall",
        "context_precision_ap_at_k",
    ]


def test_custom_template_requires_system_prompt_when_llm() -> None:
    with pytest.raises(ValueError, match="system_prompt"):
        RagEvaluationCreate(
            dataset_version_id=uuid.uuid4(),
            execution_mode="query",
            synthesis_mode="llm",
            prompt_template="custom",
            system_prompt="   ",
        )


def test_build_retrieval_config_preserves_default_and_tracks_tuning() -> None:
    ds_id = uuid.uuid4()
    default_cfg = build_retrieval_config(
        adapter="knowledge_base",
        top_k=5,
        precision_mode="at_k",
        split="test",
        datasource_id=ds_id,
    )
    assert default_cfg == {
        "top_k": 5,
        "precision_mode": "at_k",
        "split": "test",
        "datasource_id": str(ds_id),
    }

    tuned_cfg = build_retrieval_config(
        adapter="knowledge_base",
        top_k=8,
        precision_mode="ap",
        split="valid",
        datasource_id=ds_id,
        category="售后",
        retrieval_mode="keyword",
        hybrid_alpha=0.85,
        score_threshold=0.4,
        synthesis_mode="llm",
        temperature=0.2,
        prompt_template="concise_cs",
    )
    assert tuned_cfg["category"] == "售后"
    assert tuned_cfg["retrieval_mode"] == "keyword"
    assert tuned_cfg["hybrid_alpha"] == 0.85
    assert tuned_cfg["score_threshold"] == 0.4
    assert tuned_cfg["synthesis_mode"] == "llm"
    assert tuned_cfg["temperature"] == 0.2
    assert tuned_cfg["prompt_template"] == "concise_cs"


@pytest.mark.asyncio
async def test_kb_adapter_keyword_mode_threshold_and_llm_synthesis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ds_id = uuid.uuid4()
    user = SimpleNamespace(id=uuid.uuid4(), role="user")
    session = SimpleNamespace(
        get=AsyncMock(return_value=SimpleNamespace(id=ds_id, user_id=user.id, deleted_at=None))
    )
    faqs = [
        (SimpleNamespace(id=uuid.uuid4(), question="如何退款", answer="7 天内可退款", category="售后"), 0.82),
        (SimpleNamespace(id=uuid.uuid4(), question="噪音条目", answer="无关答案", category="其他"), 0.15),
    ]
    search_mock = AsyncMock(return_value=faqs)
    encode_mock = AsyncMock(return_value=[[0.1, 0.2]])

    from app.services.rag import knowledge_base as kb_mod

    monkeypatch.setattr(kb_mod.knowledge_repo, "search", search_mock)
    monkeypatch.setattr(kb_mod.embedding_service, "encode_texts", encode_mock)

    llm_mock = types.SimpleNamespace(
        model="deepseek-chat",
        chat=AsyncMock(
            return_value=SimpleNamespace(
                content="订单可在 7 天内申请全额退款。",
                model="deepseek-chat",
                usage=SimpleNamespace(input_tokens=50, output_tokens=15),
            )
        ),
    )

    adapter = KnowledgeBaseRAGAdapter(session=session, user=user, llm=llm_mock)
    result = await adapter.query(
        "退款政策是什么？",
        config={
            "datasource_id": str(ds_id),
            "top_k": 5,
            "retrieval_mode": "keyword",
            "score_threshold": 0.5,
            "synthesis_mode": "llm",
            "temperature": 0.05,
            "prompt_template": "concise_cs",
        },
    )

    # keyword 模式应跳过向量编码，并过滤掉 < 0.5 的低分片段
    encode_mock.assert_not_awaited()
    assert search_mock.await_args.kwargs["retrieval_mode"] == "keyword"
    assert len(result.contexts) == 1
    assert result.contexts[0].title == "如何退款"
    assert result.answer == "订单可在 7 天内申请全额退款。"
    assert result.token_usage == {"input": 50, "output": 15}
    assert result.prompt_snapshot["prompt_template"] == "concise_cs"

    # 若全部被阈值过滤，应短路返回拒答话术而不调用 LLM
    llm_mock.chat.reset_mock()
    filtered_result = await adapter.query(
        "未知问题",
        config={
            "datasource_id": str(ds_id),
            "retrieval_mode": "keyword",
            "score_threshold": 0.95,
            "synthesis_mode": "llm",
        },
    )
    assert filtered_result.answer == NO_MATCH_ANSWER
    llm_mock.chat.assert_not_awaited()
