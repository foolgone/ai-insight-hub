"""确定性清洗规则引擎与人工复核服务单元测试。"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.application import cleaning_rules
from app.schemas.cleaned_data import CleanedDataBatchReviewRequest, CleanedDataReviewUpdate
from app.services import cleaning_service


def test_suggest_field_mapping_chinese_and_english():
    zh_cols = ["会话ID", "买家问题", "客服回复", "发送时间", "备注"]
    mapping = cleaning_rules.suggest_field_mapping(zh_cols)
    assert mapping["user_message"] == "买家问题"
    assert mapping["ai_response"] == "客服回复"
    assert mapping["timestamp"] == "发送时间"
    assert mapping["dialogue_id"] == "会话ID"

    en_cols = ["id", "question", "answer", "created_at"]
    en_map = cleaning_rules.suggest_field_mapping(en_cols)
    assert en_map == {
        "user_message": "question",
        "ai_response": "answer",
        "timestamp": "created_at",
        "dialogue_id": "id",
    }


def test_inspect_columns_and_rule_extraction_csv():
    csv_text = (
        "编号,用户问题,客服回复,时间\n"
        "D1,我的订单什么时候发货？,您好，预计今天下午为您发出。,2026-12-06 10:00:00\n"
        "D2,可以开发票吗？,支持开具电子发票。,2026-12-06 10:05:00\n"
    )
    info = cleaning_rules.inspect_columns(csv_text, "csv", sample_size=2)
    assert info["structured"] is True
    assert info["total_rows"] == 2
    assert info["suggested_mapping"]["user_message"] == "用户问题"
    assert len(info["sample_rows"]) == 2

    dialogues = cleaning_rules.extract_dialogues_by_rules(csv_text, "csv")
    assert dialogues is not None
    assert len(dialogues) == 2
    assert dialogues[0]["dialogue_id"] == "D1"
    assert dialogues[0]["user_message"] == "我的订单什么时候发货？"
    assert dialogues[0]["ai_response"] == "您好，预计今天下午为您发出。"
    assert dialogues[0]["source"] == "rule_parser"
    assert dialogues[0]["source_order"] == 1
    assert dialogues[1]["source_order"] == 2
    assert dialogues[0]["quality_score"] == 100.0


def test_extract_dialogues_custom_mapping_and_unstructured_fallback():
    csv_text = "col_a,col_b\n你好,欢迎光临\n"
    # 自动映射无法识别 col_a/col_b → 返回 None（可回退 LLM）
    assert cleaning_rules.extract_dialogues_by_rules(csv_text, "csv") is None

    # 手工指定列映射 → 确定性成功解析
    mapped = cleaning_rules.extract_dialogues_by_rules(
        csv_text,
        "csv",
        field_mapping={"user_message": "col_a", "ai_response": "col_b"},
    )
    assert mapped is not None
    assert mapped[0]["user_message"] == "你好"
    assert mapped[0]["ai_response"] == "欢迎光临"

    # 非结构化 TXT → 返回 None（走 LLM 兜底）
    assert cleaning_rules.extract_dialogues_by_rules("这是一段纯文本对话记录", "txt") is None


def test_pii_redaction_preserves_originals_and_tags():
    dialogues = [
        {
            "dialogue_id": "1",
            "user_message": "我手机号13812345678，身份证11010119900101123X，邮箱test@example.com",
            "ai_response": "请核对银行卡6222021234567890123",
            "issues": [],
        },
        {
            "dialogue_id": "2",
            "user_message": "请问几天到货？",
            "ai_response": "一般2-3天送达。",
            "issues": [],
        },
    ]
    count = cleaning_rules.apply_pii_redaction(
        dialogues,
        rules={"phone": True, "id_card": True, "email": True, "bank_card": True},
    )
    assert count == 1
    assert "[手机号已脱敏]" in dialogues[0]["user_message"]
    assert "[身份证已脱敏]" in dialogues[0]["user_message"]
    assert "[邮箱已脱敏]" in dialogues[0]["user_message"]
    assert "[银行卡已脱敏]" in dialogues[0]["ai_response"]
    assert "13812345678" in dialogues[0]["original_user_message"]
    assert "6222021234567890123" in dialogues[0]["original_ai_response"]
    assert "pii_redacted" in dialogues[0]["issues"]
    assert "original_user_message" not in dialogues[1]


def test_deduplicate_mark_and_drop_modes():
    rows = [
        {"dialogue_id": "1", "user_message": "怎么退货", "ai_response": "在订单页申请", "issues": []},
        {"dialogue_id": "2", "user_message": "怎么退货", "ai_response": "在订单页申请", "issues": []},
        {"dialogue_id": "3", "user_message": "开发票", "ai_response": "支持电子发票", "issues": []},
    ]
    marked, hits = cleaning_rules.deduplicate_dialogues(
        [dict(r, issues=list(r["issues"])) for r in rows], mode="mark"
    )
    assert len(marked) == 3
    assert hits == 1
    assert "duplicate" in marked[1]["issues"]

    dropped, drop_hits = cleaning_rules.deduplicate_dialogues(
        [dict(r, issues=list(r["issues"])) for r in rows], mode="drop"
    )
    assert len(dropped) == 2
    assert drop_hits == 1
    assert [d["dialogue_id"] for d in dropped] == ["1", "3"]


@pytest.mark.asyncio
async def test_review_cleaned_data_preserves_original_on_first_edit():
    ds_id = uuid.uuid4()
    data_id = uuid.uuid4()
    user = SimpleNamespace(id=uuid.uuid4(), role="user")
    item = SimpleNamespace(
        id=data_id,
        datasource_id=ds_id,
        user_message="原始问句",
        ai_response="原始回复",
        original_user_message=None,
        original_ai_response=None,
        quality_score=70.0,
        issues=["duplicate"],
        review_status="pending",
        reviewed_by=None,
        reviewed_at=None,
        review_note=None,
    )
    session = AsyncMock()
    with patch.object(cleaning_service, "get_cleaned_data", new=AsyncMock(return_value=item)):
        updated = await cleaning_service.review_cleaned_data(
            session,
            user=user,
            datasource_id=ds_id,
            data_id=data_id,
            payload=CleanedDataReviewUpdate(
                user_message="人工修正后的问句",
                quality_score=95.0,
                review_status="approved",
                review_note="已核对",
            ),
        )
    assert updated.original_user_message == "原始问句"
    assert updated.user_message == "人工修正后的问句"
    assert updated.quality_score == 95.0
    assert updated.review_status == "approved"
    assert updated.reviewed_by == user.id


@pytest.mark.asyncio
async def test_batch_review_cleaned_data_delegates_to_repo():
    ds_id = uuid.uuid4()
    user = SimpleNamespace(id=uuid.uuid4(), role="user")
    ds = SimpleNamespace(id=ds_id, user_id=user.id, deleted_at=None)
    session = AsyncMock()
    session.get = AsyncMock(return_value=ds)

    ids = [uuid.uuid4(), uuid.uuid4()]
    with patch.object(
        cleaning_service.cleaned_repo, "batch_update_review", new=AsyncMock(return_value=2)
    ) as mock_batch:
        count = await cleaning_service.batch_review_cleaned_data(
            session,
            user=user,
            datasource_id=ds_id,
            payload=CleanedDataBatchReviewRequest(ids=ids, review_status="discarded"),
        )
    assert count == 2
    mock_batch.assert_awaited_once()


@pytest.mark.asyncio
async def test_persist_dialogues_preserves_source_order():
    ds_id = uuid.uuid4()
    raw = SimpleNamespace(id=uuid.uuid4(), datasource_id=ds_id)
    captured_rows = []

    async def _fake_insert(session, rows):
        captured_rows.extend(rows)
        return [(uuid.uuid4(), r["quality_score"]) for r in rows]

    with patch.object(
        cleaning_service.cleaned_repo, "insert_ignore_conflicts", side_effect=_fake_insert
    ):
        await cleaning_service.persist_dialogues(
            AsyncMock(),
            raw=raw,
            result_data={
                "dialogues": [
                    {
                        "dialogue_id": "D10",
                        "source_order": 3,
                        "user_message": "第三条",
                        "ai_response": "答3",
                        "source": "rule_parser",
                    },
                    {
                        "dialogue_id": "fallback-id",
                        "user_message": "兜底顺序",
                        "ai_response": "答兜底",
                        "source": "llm",
                    },
                ]
            },
            agent_version="rule-1.0",
            duration=0.0,
            token_usage={"input": 0, "output": 0},
        )

    assert [row["source_order"] for row in captured_rows] == [3, 2]
    assert [row["metadata"]["source_order"] for row in captured_rows] == [3, 2]
