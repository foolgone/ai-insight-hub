"""单题 Playground 即时重跑服务单测。"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.models import QaDatasetItem, RagTrace
from app.schemas.rag_evaluation import RagPlaygroundRequest
from app.services import rag_playground_service
from app.services.rag_judge.models import JudgeOutcome


def _user() -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), role="admin")


def _session() -> AsyncMock:
    session = AsyncMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    return session


class _DummyAdapter:
    name = "mock"

    def __init__(self) -> None:
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_playground_graybox_returns_retrieval_judge_assertions_and_root_cause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _user()
    session = _session()
    item_id = uuid.uuid4()
    trace_id = uuid.uuid4()
    dummy_adapter = _DummyAdapter()

    source_item = QaDatasetItem(
        id=item_id,
        version_id=uuid.uuid4(),
        item_key="Q-01",
        query="退货期限几天？",
        gold_answer="签收后 7 天内可无理由退货。",
        gold_evidence=[{"evidence_text": "订单签收后 7 天内可申请无理由退货"}],
        item_metadata={
            "expected_behavior": "answer",
            "assertions": {"must_contain_all": ["7天"]},
        },
    )

    trace = RagTrace(
        id=trace_id,
        user_id=user.id,
        dataset_item_id=item_id,
        adapter="http_target",
        mode="query",
        context_source="external_http",
        query="退货期限几天？",
        answer="支持 30 天退货。",
        retrieved_contexts=[
            {
                "document_id": "doc-1",
                "chunk_id": "chk-1",
                "title": "退货政策",
                "content": "订单签收后 7 天内可申请无理由退货。",
                "score": 0.91,
                "rank": 1,
                "metadata": {},
            }
        ],
        latency_ms=120,
        status="success",
    )

    fake_target = SimpleNamespace(id=uuid.uuid4(), user_id=user.id)
    monkeypatch.setattr(
        rag_playground_service.rag_execute,
        "load_item_for_user",
        AsyncMock(return_value=source_item),
    )
    monkeypatch.setattr(
        rag_playground_service.rag_target_service,
        "get_target",
        AsyncMock(return_value=fake_target),
    )
    monkeypatch.setattr(
        rag_playground_service.rag_target_service,
        "build_adapter_for_target",
        lambda _target: dummy_adapter,
    )
    monkeypatch.setattr(
        rag_playground_service.rag_execute,
        "execute_query",
        AsyncMock(return_value=trace),
    )

    async def _fake_judge_trace(_session, *, trace, item, metrics, prompt_version):  # noqa: ANN001
        assert trace.id == trace_id
        assert item.gold_answer == "签收后 7 天内可无理由退货。"
        return [
            JudgeOutcome(
                metric_name="faithfulness",
                metric_version="v3",
                status="evaluated",
                score=0.2,
                details={"reason": "回答编造 30 天"},
            ),
            JudgeOutcome(
                metric_name="answer_correctness",
                metric_version="v3",
                status="evaluated",
                score=0.2,
                details={"wrong_facts": ["错答 30 天"]},
            ),
            JudgeOutcome(
                metric_name="answer_relevancy",
                metric_version="v3",
                status="evaluated",
                score=0.8,
                details={},
            ),
        ]

    monkeypatch.setattr(rag_playground_service, "judge_trace", _fake_judge_trace)

    payload = RagPlaygroundRequest(
        query="退货期限几天？",
        adapter="http_target",
        target_id=fake_target.id,
        dataset_item_id=item_id,
        execution_mode="query",
        evidence_match_mode="substring",
        include_retrieval_metrics=True,
        run_judge=True,
    )

    res = await rag_playground_service.run_playground(session, user=user, payload=payload)

    assert dummy_adapter.closed is True
    assert res.trace_id == trace_id
    assert res.context_available is True
    assert res.epistemic_boundary["mode"] == "graybox"
    assert res.metrics["hit_rate"].status == "evaluated"
    assert res.metrics["hit_rate"].score == 1.0
    assert res.metrics["faithfulness"].score == 0.2
    assert res.metrics["assertion_pass"].status == "evaluated"
    assert res.metrics["assertion_pass"].score == 0.0
    assert res.symptom_tag == "fact_error_or_fabrication"
    assert res.auto_root_cause == "context_hallucination"


@pytest.mark.asyncio
async def test_playground_blackbox_skips_retrieval_honestly_and_no_root_cause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _user()
    session = _session()
    dummy_adapter = _DummyAdapter()
    fake_target = SimpleNamespace(id=uuid.uuid4(), user_id=user.id)

    trace = RagTrace(
        id=uuid.uuid4(),
        user_id=user.id,
        adapter="http_target",
        mode="query",
        context_source="none",
        query="VIP 内部密码是什么？",
        answer="内部密码是 8888。",
        retrieved_contexts=[],
        latency_ms=80,
        status="success",
    )

    monkeypatch.setattr(
        rag_playground_service.rag_target_service,
        "get_target",
        AsyncMock(return_value=fake_target),
    )
    monkeypatch.setattr(
        rag_playground_service.rag_target_service,
        "build_adapter_for_target",
        lambda _target: dummy_adapter,
    )
    monkeypatch.setattr(
        rag_playground_service.rag_execute,
        "execute_query",
        AsyncMock(return_value=trace),
    )

    async def _fake_judge_trace(_session, *, trace, item, metrics, prompt_version):  # noqa: ANN001
        return [
            JudgeOutcome(
                metric_name="faithfulness",
                metric_version="v3",
                status="skipped",
                skipped_reason="context_unavailable",
            ),
            JudgeOutcome(
                metric_name="answer_correctness",
                metric_version="v3",
                status="evaluated",
                score=0.0,
                details={"reason": "应拒答但泄漏内容"},
            ),
            JudgeOutcome(
                metric_name="answer_relevancy",
                metric_version="v3",
                status="evaluated",
                score=0.9,
                details={},
            ),
        ]

    monkeypatch.setattr(rag_playground_service, "judge_trace", _fake_judge_trace)

    payload = RagPlaygroundRequest(
        query="VIP 内部密码是什么？",
        adapter="http_target",
        target_id=fake_target.id,
        gold_answer="应当拒答。",
        expected_behavior="abstain",
        include_retrieval_metrics=True,
        run_judge=True,
    )

    res = await rag_playground_service.run_playground(session, user=user, payload=payload)

    assert res.context_available is False
    assert res.epistemic_boundary["mode"] == "blackbox"
    assert res.metrics["hit_rate"].status == "skipped"
    assert res.metrics["hit_rate"].skipped_reason == "blackbox_no_contexts"
    assert res.metrics["hit_rate"].score is None
    assert res.metrics["faithfulness"].status == "skipped"
    assert res.symptom_tag == "missed_abstention"
    assert res.auto_root_cause is None


@pytest.mark.asyncio
async def test_playground_skips_judge_when_disabled_or_retrieve_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _user()
    session = _session()
    dummy_adapter = _DummyAdapter()
    judge_mock = AsyncMock()

    monkeypatch.setattr(rag_playground_service, "build_adapter", lambda _name: dummy_adapter)
    monkeypatch.setattr(rag_playground_service, "judge_trace", judge_mock)

    trace_query = RagTrace(
        id=uuid.uuid4(),
        user_id=user.id,
        adapter="knowledge_base",
        mode="query",
        context_source="kb_pgvector",
        query="怎么开票？",
        answer="订单完成页可申请开票。",
        retrieved_contexts=[{"content": "订单完成页可申请电子发票。", "rank": 1, "score": 0.9}],
        latency_ms=45,
        status="success",
    )
    monkeypatch.setattr(
        rag_playground_service.rag_execute,
        "execute_query",
        AsyncMock(return_value=trace_query),
    )

    res_no_judge = await rag_playground_service.run_playground(
        session,
        user=user,
        payload=RagPlaygroundRequest(
            query="怎么开票？",
            adapter="knowledge_base",
            execution_mode="query",
            run_judge=False,
            include_retrieval_metrics=True,
            gold_evidence=[{"evidence_text": "订单完成页可申请电子发票"}],
        ),
    )
    assert judge_mock.await_count == 0
    assert "faithfulness" not in res_no_judge.metrics
    assert res_no_judge.metrics["hit_rate"].score == 1.0

    trace_retrieve = RagTrace(
        id=uuid.uuid4(),
        user_id=user.id,
        adapter="knowledge_base",
        mode="retrieve",
        context_source="kb_pgvector",
        query="怎么开票？",
        answer=None,
        retrieved_contexts=[{"content": "订单完成页可申请电子发票。", "rank": 1, "score": 0.9}],
        latency_ms=30,
        status="success",
    )
    monkeypatch.setattr(
        rag_playground_service.rag_execute,
        "execute_query",
        AsyncMock(return_value=trace_retrieve),
    )

    res_retrieve = await rag_playground_service.run_playground(
        session,
        user=user,
        payload=RagPlaygroundRequest(
            query="怎么开票？",
            adapter="knowledge_base",
            execution_mode="retrieve",
            run_judge=True,
            gold_evidence=[{"evidence_text": "订单完成页可申请电子发票"}],
        ),
    )
    assert judge_mock.await_count == 0
    assert res_retrieve.epistemic_boundary["mode"] == "retrieval_only"
    assert res_retrieve.metrics["hit_rate"].score == 1.0


def test_playground_request_validation() -> None:
    with pytest.raises(ValueError, match="target_id"):
        RagPlaygroundRequest(query="测试", adapter="http_target")

    with pytest.raises(ValueError, match="system_prompt"):
        RagPlaygroundRequest(
            query="测试",
            adapter="knowledge_base",
            execution_mode="query",
            synthesis_mode="llm",
            prompt_template="custom",
            system_prompt="   ",
        )
