"""对话/知识库自动生成 QA 草稿单测（P2）。"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import DataSourceNotFoundError, QaDatasetImmutableError
from app.schemas.qa_dataset import QaDatasetGenerateDraftRequest
from app.services import qa_dataset_service


def _fake_user() -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), tenant_id=uuid.uuid4(), role="tenant_admin")


async def test_generate_draft_from_knowledge_and_dialogues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _fake_user()
    dataset = SimpleNamespace(id=uuid.uuid4(), user_id=user.id, name="自动草稿集")
    version = SimpleNamespace(id=uuid.uuid4(), dataset_id=dataset.id, version=1, status="draft")
    datasource = SimpleNamespace(
        id=uuid.uuid4(), user_id=user.id, tenant_id=user.tenant_id, deleted_at=None
    )
    session = AsyncMock()

    faq_ok = SimpleNamespace(
        id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        question="退款多久到账？",
        answer="审核通过后 3-5 个工作日内原路退回您的支付账户。",
        category="售后",
    )
    faq_dup = SimpleNamespace(
        id=uuid.UUID("22222222-2222-2222-2222-222222222222"),
        question="重复问题",
        answer="审核通过后 3-5 个工作日内原路退回。",
        category="售后",
    )
    conv_ok = SimpleNamespace(
        dialogue_id=uuid.UUID("33333333-3333-3333-3333-333333333333"),
        user_message="发货时效是多久？",
        ai_response="付款后 48 小时内发货。",
        quality_score=90.0,
    )
    conv_mono = SimpleNamespace(
        dialogue_id=uuid.UUID("44444444-4444-4444-4444-444444444444"),
        user_message="单声道记录只有客户说话",
        ai_response="   ",
        quality_score=None,
    )

    inserted: list[object] = []

    async def fake_add_items(_session, rows):
        inserted.extend(rows)

    monkeypatch.setattr(qa_dataset_service, "_dataset_or_404", AsyncMock(return_value=dataset))
    monkeypatch.setattr(qa_dataset_service, "_version_or_404", AsyncMock(return_value=version))
    monkeypatch.setattr(
        qa_dataset_service.repo, "get_source_datasource", AsyncMock(return_value=datasource)
    )
    monkeypatch.setattr(qa_dataset_service, "require_tenant", lambda *_a, **_kw: None)
    monkeypatch.setattr(qa_dataset_service, "assert_owner", lambda *_a, **_kw: None)
    monkeypatch.setattr(qa_dataset_service, "tenant_id_for_write", lambda _u: user.tenant_id)
    monkeypatch.setattr(
        qa_dataset_service.repo,
        "existing_item_keys",
        AsyncMock(return_value={"kb-22222222"}),
    )
    monkeypatch.setattr(
        qa_dataset_service.repo,
        "list_active_faqs_for_draft",
        AsyncMock(return_value=[faq_ok, faq_dup]),
    )
    monkeypatch.setattr(
        qa_dataset_service.repo,
        "list_cleaned_dialogues_for_draft",
        AsyncMock(return_value=[conv_ok, conv_mono]),
    )
    monkeypatch.setattr(qa_dataset_service.repo, "add_items", fake_add_items)
    monkeypatch.setattr(qa_dataset_service.repo, "count_items", AsyncMock(return_value=3))
    monkeypatch.setattr(qa_dataset_service.repo, "update_version_counts", AsyncMock())

    result = await qa_dataset_service.generate_draft_items(
        session,
        user=user,
        dataset_id=dataset.id,
        version_id=version.id,
        payload=QaDatasetGenerateDraftRequest(
            datasource_id=datasource.id, source="both", limit=10, split="valid"
        ),
    )

    assert result.generated == 2
    assert result.skipped_duplicates == 1
    assert result.skipped_invalid == 1
    assert result.version_item_count == 3
    assert len(inserted) == 2

    kb_item = inserted[0]
    assert kb_item.item_key == "kb-11111111"
    assert kb_item.split == "valid"
    assert kb_item.source == "knowledge"
    assert len(kb_item.gold_evidence) == 1
    assert kb_item.gold_evidence[0]["document_id"] == f"kb:{faq_ok.id}"

    conv_item = inserted[1]
    assert conv_item.item_key == "conv-33333333"
    assert conv_item.source == "conv"
    assert len(conv_item.gold_evidence) == 1
    assert conv_item.gold_evidence[0]["document_id"] == f"conv:{conv_ok.dialogue_id}"


async def test_generate_draft_rejects_published_version_and_missing_datasource(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _fake_user()
    dataset = SimpleNamespace(id=uuid.uuid4(), user_id=user.id, name="自动草稿集")
    published = SimpleNamespace(
        id=uuid.uuid4(), dataset_id=dataset.id, version=1, status="published"
    )
    draft = SimpleNamespace(id=uuid.uuid4(), dataset_id=dataset.id, version=2, status="draft")
    session = AsyncMock()
    payload = QaDatasetGenerateDraftRequest(datasource_id=uuid.uuid4(), source="knowledge")

    monkeypatch.setattr(qa_dataset_service, "_dataset_or_404", AsyncMock(return_value=dataset))
    monkeypatch.setattr(qa_dataset_service, "_version_or_404", AsyncMock(return_value=published))
    with pytest.raises(QaDatasetImmutableError):
        await qa_dataset_service.generate_draft_items(
            session, user=user, dataset_id=dataset.id, version_id=published.id, payload=payload
        )

    monkeypatch.setattr(qa_dataset_service, "_version_or_404", AsyncMock(return_value=draft))
    monkeypatch.setattr(
        qa_dataset_service.repo, "get_source_datasource", AsyncMock(return_value=None)
    )
    with pytest.raises(DataSourceNotFoundError):
        await qa_dataset_service.generate_draft_items(
            session, user=user, dataset_id=dataset.id, version_id=draft.id, payload=payload
        )
