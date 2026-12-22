"""B-314 cleaned-data API 集成测试。"""
from __future__ import annotations

import uuid
from datetime import datetime

import pytest

from app.core.security import hash_password
from tests.factories import (
    UserFactory,
    persist,
    persist_cleaned,
)

pytestmark = pytest.mark.integration


async def _create_datasource(client, auth_headers) -> str:
    response = await client.post(
        "/api/v1/datasources",
        headers=auth_headers,
        json={"name": "cleaned-api-ds", "type": "customer_service"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _seed_cleaned(db_session, datasource_id: str, **overrides) -> object:
    payload = {
        "timestamp": datetime(2025, 1, 15, 10, 30, 0),
        "quality_score": 90.0,
        "issues": [],
    }
    payload.update(overrides)
    return await persist_cleaned(db_session, uuid.UUID(datasource_id), **payload)


async def test_list_and_detail(client, auth_headers, db_session) -> None:
    datasource_id = await _create_datasource(client, auth_headers)
    item = await _seed_cleaned(db_session, datasource_id, quality_score=95.0)
    await _seed_cleaned(db_session, datasource_id, quality_score=55.0)

    listed = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data",
        headers=auth_headers,
        params={"sort": "-quality_score"},
    )

    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["pagination"]["total"] == 2
    assert body["items"][0]["quality_score"] == 95.0
    assert "metadata" in body["items"][0]
    assert "metadata_" not in body["items"][0]
    assert "userMessage" not in body["items"][0]

    detail = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data/{item.id}",
        headers=auth_headers,
    )
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["id"] == str(item.id)
    assert detail_body["datasource_id"] == datasource_id
    assert "agent_version" in detail_body


async def test_filters(client, auth_headers, db_session) -> None:
    datasource_id = await _create_datasource(client, auth_headers)
    await _seed_cleaned(db_session, datasource_id, quality_score=95.0, issues=[])
    await _seed_cleaned(db_session, datasource_id, quality_score=55.0, issues=["x"])
    await _seed_cleaned(db_session, datasource_id, quality_score=75.0, issues=[])

    high = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data",
        headers=auth_headers,
        params={"quality_score_min": 60},
    )
    assert high.json()["pagination"]["total"] == 2

    with_issues = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data",
        headers=auth_headers,
        params={"has_issues": True},
    )
    assert with_issues.json()["pagination"]["total"] == 1

    without_issues = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data",
        headers=auth_headers,
        params={"has_issues": False},
    )
    assert without_issues.json()["pagination"]["total"] == 2


async def test_detail_not_found(client, auth_headers) -> None:
    datasource_id = await _create_datasource(client, auth_headers)

    response = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data/{uuid.uuid4()}",
        headers=auth_headers,
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CLEANED_DATA_NOT_FOUND"


async def test_other_user_forbidden(client, auth_headers, db_session) -> None:
    datasource_id = await _create_datasource(client, auth_headers)
    other = UserFactory(password_hash=hash_password("other12345"))
    await persist(db_session, other)
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": other.email, "password": "other12345"},
    )
    token = login.json()["access_token"]

    response = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "AUTH_FORBIDDEN"


async def test_triage_summary_and_extended_filters(client, auth_headers, db_session) -> None:
    datasource_id = await _create_datasource(client, auth_headers)
    # 绿区：>=85 且无问题
    await _seed_cleaned(
        db_session,
        datasource_id,
        quality_score=92.0,
        issues=[],
        user_message="如何申请发票？",
        ai_response="订单完成后可在详情页申请电子发票。",
    )
    # 灰区 1：分数 70
    await _seed_cleaned(
        db_session,
        datasource_id,
        quality_score=70.0,
        issues=["duplicate"],
        user_message="测试对话：怎么退款",
        ai_response="7天内可申请退款。",
    )
    # 灰区 2：高分但有脱敏问题
    await _seed_cleaned(
        db_session,
        datasource_id,
        quality_score=90.0,
        issues=["pii_redacted", "pii:phone"],
        user_message="我的电话是 [手机号已脱敏]",
        ai_response="已为您登记联系信息。",
    )
    # 红区 1：低分 < 40
    await _seed_cleaned(
        db_session,
        datasource_id,
        quality_score=25.0,
        issues=[],
        user_message="在吗",
        ai_response="嗯",
    )
    # 红区 2：AI 回复为空（单声道或脏数据）
    await _seed_cleaned(
        db_session,
        datasource_id,
        quality_score=88.0,
        issues=[],
        user_message="喂喂喂",
        ai_response="   ",
    )

    summary_resp = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data/review-summary",
        headers=auth_headers,
    )
    assert summary_resp.status_code == 200, summary_resp.text
    summary = summary_resp.json()
    assert summary["total"] == 5
    assert summary["pending"] == 5
    assert summary["triage"] == {"green": 1, "gray": 2, "red": 2}
    assert summary["triage_pending"] == {"green": 1, "gray": 2, "red": 2}

    for zone, expected in (("green", 1), ("gray", 2), ("red", 2)):
        resp = await client.get(
            f"/api/v1/datasources/{datasource_id}/cleaned-data",
            headers=auth_headers,
            params={"triage_zone": zone},
        )
        assert resp.status_code == 200
        assert resp.json()["pagination"]["total"] == expected

    by_search = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data",
        headers=auth_headers,
        params={"search": "测试对话"},
    )
    assert by_search.json()["pagination"]["total"] == 1

    by_issue = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data",
        headers=auth_headers,
        params={"issue": "pii_redacted"},
    )
    assert by_issue.json()["pagination"]["total"] == 1


async def test_batch_review_by_filter(client, auth_headers, db_session) -> None:
    datasource_id = await _create_datasource(client, auth_headers)
    await _seed_cleaned(db_session, datasource_id, quality_score=95.0, issues=[])
    await _seed_cleaned(db_session, datasource_id, quality_score=88.0, issues=[])
    await _seed_cleaned(db_session, datasource_id, quality_score=65.0, issues=["duplicate"])
    await _seed_cleaned(db_session, datasource_id, quality_score=20.0, issues=[])

    # 一键通过所有绿区待审记录
    approve_green = await client.post(
        f"/api/v1/datasources/{datasource_id}/cleaned-data/batch-review-by-filter",
        headers=auth_headers,
        json={
            "review_status": "approved",
            "triage_zone": "green",
            "current_review_status": "pending",
        },
    )
    assert approve_green.status_code == 200, approve_green.text
    assert approve_green.json() == {"updated_count": 2, "review_status": "approved"}

    # 一键丢弃所有红区待审记录
    discard_red = await client.post(
        f"/api/v1/datasources/{datasource_id}/cleaned-data/batch-review-by-filter",
        headers=auth_headers,
        json={
            "review_status": "discarded",
            "triage_zone": "red",
            "current_review_status": "pending",
            "review_note": "红区自动筛除",
        },
    )
    assert discard_red.status_code == 200, discard_red.text
    assert discard_red.json() == {"updated_count": 1, "review_status": "discarded"}

    # 只剩灰区 1 条待人工复核
    summary = (
        await client.get(
            f"/api/v1/datasources/{datasource_id}/cleaned-data/review-summary",
            headers=auth_headers,
        )
    ).json()
    assert summary["approved"] == 2
    assert summary["discarded"] == 1
    assert summary["pending"] == 1
    assert summary["triage_pending"] == {"green": 0, "gray": 1, "red": 0}


async def test_default_source_ordering(client, auth_headers, db_session) -> None:
    """默认按原始顺序排列：对话(csv/json/xlsx) → 录音转写(media) → 文本(txt)，同文件按数值序。"""
    from app.models import RawData

    datasource_id = await _create_datasource(client, auth_headers)
    ds_uuid = uuid.UUID(datasource_id)

    # 故意打乱 RawData 创建时间：文本最早、转写居中、对话最晚
    raw_txt = RawData(
        datasource_id=ds_uuid,
        raw_content={"format": "txt", "text": "raw txt"},
        status="completed",
        created_at=datetime(2025, 1, 1, 8, 0, 0),
    )
    raw_media = RawData(
        datasource_id=ds_uuid,
        raw_content={"format": "media", "text": "raw audio"},
        status="completed",
        created_at=datetime(2025, 1, 1, 9, 0, 0),
    )
    raw_csv = RawData(
        datasource_id=ds_uuid,
        raw_content={"format": "csv", "text": "raw csv"},
        status="completed",
        created_at=datetime(2025, 1, 1, 10, 0, 0),
    )
    db_session.add_all([raw_txt, raw_media, raw_csv])
    await db_session.flush()

    # 写入顺序也故意打乱；包含 2 与 10 以验证按整数序而非字典序
    await _seed_cleaned(
        db_session,
        datasource_id,
        raw_data_id=raw_txt.id,
        source_order=2,
        user_message="txt-2",
        quality_score=99.0,
        metadata_={"source": "llm"},
    )
    await _seed_cleaned(
        db_session,
        datasource_id,
        raw_data_id=raw_txt.id,
        source_order=1,
        user_message="txt-1",
        quality_score=10.0,
        metadata_={"source": "llm"},
    )
    await _seed_cleaned(
        db_session,
        datasource_id,
        raw_data_id=raw_media.id,
        source_order=10,
        user_message="media-10",
        quality_score=50.0,
        metadata_={"source": "asr_structured"},
    )
    await _seed_cleaned(
        db_session,
        datasource_id,
        raw_data_id=raw_media.id,
        source_order=2,
        user_message="media-2",
        quality_score=60.0,
        metadata_={"source": "asr_structured"},
    )
    await _seed_cleaned(
        db_session,
        datasource_id,
        raw_data_id=raw_media.id,
        source_order=1,
        user_message="media-1",
        quality_score=70.0,
        metadata_={"source": "asr_structured"},
    )
    await _seed_cleaned(
        db_session,
        datasource_id,
        raw_data_id=raw_csv.id,
        source_order=2,
        user_message="csv-2",
        quality_score=40.0,
        metadata_={"source": "rule_parser"},
    )
    await _seed_cleaned(
        db_session,
        datasource_id,
        raw_data_id=raw_csv.id,
        source_order=1,
        user_message="csv-1",
        quality_score=30.0,
        metadata_={"source": "rule_parser"},
    )

    expected = ["csv-1", "csv-2", "media-1", "media-2", "media-10", "txt-1", "txt-2"]

    default_resp = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data",
        headers=auth_headers,
    )
    assert default_resp.status_code == 200, default_resp.text
    default_items = default_resp.json()["items"]
    assert [item["user_message"] for item in default_items] == expected
    assert default_items[0]["source_order"] == 1
    assert default_items[0]["raw_data_id"] == str(raw_csv.id)

    explicit_resp = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data",
        headers=auth_headers,
        params={"sort": "source_order"},
    )
    assert explicit_resp.status_code == 200, explicit_resp.text
    assert [item["user_message"] for item in explicit_resp.json()["items"]] == expected

    # 显式指定质量分倒序时仍按质量分排序
    by_score_resp = await client.get(
        f"/api/v1/datasources/{datasource_id}/cleaned-data",
        headers=auth_headers,
        params={"sort": "-quality_score"},
    )
    assert by_score_resp.status_code == 200, by_score_resp.text
    assert by_score_resp.json()["items"][0]["user_message"] == "txt-2"
