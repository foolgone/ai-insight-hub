"""QA 数据集归档与受保护删除单测（P1）。"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import QaDatasetImmutableError
from app.services import qa_dataset_service


def _fake_user() -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), tenant_id=uuid.uuid4(), role="tenant_admin")


def _fake_dataset(user_id: uuid.UUID) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), user_id=user_id, name="售后评测集")


def _fake_version(dataset_id: uuid.UUID, status: str) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), dataset_id=dataset_id, version=1, status=status)


async def test_archive_version_state_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    user = _fake_user()
    dataset = _fake_dataset(user.id)
    session = AsyncMock()

    published = _fake_version(dataset.id, "published")
    monkeypatch.setattr(qa_dataset_service, "_dataset_or_404", AsyncMock(return_value=dataset))
    monkeypatch.setattr(qa_dataset_service, "_version_or_404", AsyncMock(return_value=published))

    archived = await qa_dataset_service.archive_version(
        session, user=user, dataset_id=dataset.id, version_id=published.id
    )
    assert archived.status == "archived"
    session.flush.assert_awaited_once()
    session.refresh.assert_awaited_once_with(published)

    # draft 不可归档
    draft = _fake_version(dataset.id, "draft")
    monkeypatch.setattr(qa_dataset_service, "_version_or_404", AsyncMock(return_value=draft))
    with pytest.raises(QaDatasetImmutableError, match="草稿版本无需归档"):
        await qa_dataset_service.archive_version(
            session, user=user, dataset_id=dataset.id, version_id=draft.id
        )

    # 已归档不可重复归档
    already = _fake_version(dataset.id, "archived")
    monkeypatch.setattr(qa_dataset_service, "_version_or_404", AsyncMock(return_value=already))
    with pytest.raises(QaDatasetImmutableError, match="已处于归档状态"):
        await qa_dataset_service.archive_version(
            session, user=user, dataset_id=dataset.id, version_id=already.id
        )


async def test_delete_version_rules_and_integrity_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    user = _fake_user()
    dataset = _fake_dataset(user.id)
    session = AsyncMock()
    monkeypatch.setattr(qa_dataset_service, "_dataset_or_404", AsyncMock(return_value=dataset))

    # published 不可单独删除
    published = _fake_version(dataset.id, "published")
    monkeypatch.setattr(qa_dataset_service, "_version_or_404", AsyncMock(return_value=published))
    with pytest.raises(QaDatasetImmutableError, match="不可删除"):
        await qa_dataset_service.delete_version(
            session, user=user, dataset_id=dataset.id, version_id=published.id
        )

    # draft 被评测引用不可删除
    draft = _fake_version(dataset.id, "draft")
    monkeypatch.setattr(qa_dataset_service, "_version_or_404", AsyncMock(return_value=draft))
    monkeypatch.setattr(
        qa_dataset_service.repo,
        "has_evaluation_refs_for_version",
        AsyncMock(return_value=True),
    )
    with pytest.raises(QaDatasetImmutableError, match="已被评测记录引用"):
        await qa_dataset_service.delete_version(
            session, user=user, dataset_id=dataset.id, version_id=draft.id
        )

    # draft 无引用可删除
    delete_mock = AsyncMock()
    monkeypatch.setattr(
        qa_dataset_service.repo,
        "has_evaluation_refs_for_version",
        AsyncMock(return_value=False),
    )
    monkeypatch.setattr(qa_dataset_service.repo, "delete_version", delete_mock)
    await qa_dataset_service.delete_version(
        session, user=user, dataset_id=dataset.id, version_id=draft.id
    )
    delete_mock.assert_awaited_once_with(session, draft)

    # 并发外键冲突立即转 409，不再操作 session
    monkeypatch.setattr(
        qa_dataset_service.repo,
        "delete_version",
        AsyncMock(side_effect=IntegrityError("DELETE", {}, Exception("fk"))),
    )
    with pytest.raises(QaDatasetImmutableError, match="已被评测记录引用"):
        await qa_dataset_service.delete_version(
            session, user=user, dataset_id=dataset.id, version_id=draft.id
        )


async def test_delete_dataset_rules_and_integrity_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    user = _fake_user()
    dataset = _fake_dataset(user.id)
    session = AsyncMock()
    monkeypatch.setattr(qa_dataset_service, "_dataset_or_404", AsyncMock(return_value=dataset))

    # 存在评测引用 -> 409 并引导归档
    monkeypatch.setattr(
        qa_dataset_service.repo,
        "has_evaluation_refs_for_dataset",
        AsyncMock(return_value=True),
    )
    with pytest.raises(QaDatasetImmutableError, match="请改用版本归档"):
        await qa_dataset_service.delete_dataset(session, user=user, dataset_id=dataset.id)

    # 无引用 -> 删除成功
    delete_mock = AsyncMock()
    monkeypatch.setattr(
        qa_dataset_service.repo,
        "has_evaluation_refs_for_dataset",
        AsyncMock(return_value=False),
    )
    monkeypatch.setattr(qa_dataset_service.repo, "delete_dataset", delete_mock)
    await qa_dataset_service.delete_dataset(session, user=user, dataset_id=dataset.id)
    delete_mock.assert_awaited_once_with(session, dataset)

    # 并发外键冲突 -> 立即转 409
    monkeypatch.setattr(
        qa_dataset_service.repo,
        "delete_dataset",
        AsyncMock(side_effect=IntegrityError("DELETE", {}, Exception("fk"))),
    )
    with pytest.raises(QaDatasetImmutableError, match="请改用版本归档"):
        await qa_dataset_service.delete_dataset(session, user=user, dataset_id=dataset.id)
