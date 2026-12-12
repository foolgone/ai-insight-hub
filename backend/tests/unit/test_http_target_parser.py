"""通用 HTTP Target 解析器、URL 防护与适配器单测（Phase 4 1A）。

全部零数据库 / 零真实外网请求（使用 httpx.MockTransport）。
"""
from __future__ import annotations

import json

import httpx
import pytest

from app.application.http_target_parser import (
    TARGET_PRESETS,
    build_header_preview,
    extract_by_path,
    mask_header_value,
    normalize_contexts,
    parse_sse_stream,
    render_request_template,
)
from app.core.config import settings
from app.core.url_guard import (
    UnsafeUrlError,
    assert_safe_base_url,
    assert_safe_rag_target_url,
)
from app.services.rag.http_generic import (
    HttpGenericRAGAdapter,
    HttpTargetError,
    HttpTargetRuntimeConfig,
)

pytestmark = pytest.mark.unit


def test_presets_cover_expected_vendors() -> None:
    names = {item["preset_type"] for item in TARGET_PRESETS}
    assert names == {"dify", "fastgpt", "weknora", "openai_compatible", "custom"}


def test_mask_and_preview_headers() -> None:
    assert mask_header_value("Bearer sk-1234567890abcdef") == "Bearer ****cdef"
    assert mask_header_value("short") == "****"
    preview = build_header_preview({"Authorization": "Bearer secret-9999", "  ": "skip"})
    assert preview == [{"key": "Authorization", "masked": "Bearer ****9999"}]


def test_render_request_template_preserves_types() -> None:
    tpl = {
        "query": "问题：{{query}}",
        "raw_query": "{{query}}",
        "top_k": "{{top_k}}",
        "history": "{{history}}",
        "messages": [{"role": "user", "content": "{{query}}"}],
    }
    rendered = render_request_template(
        tpl,
        query="怎么退款？",
        top_k=8,
        history=[{"role": "user", "content": "hi"}],
    )
    assert rendered["query"] == "问题：怎么退款？"
    assert rendered["raw_query"] == "怎么退款？"
    assert rendered["top_k"] == 8
    assert rendered["history"] == [{"role": "user", "content": "hi"}]
    assert rendered["messages"] == [{"role": "user", "content": "怎么退款？"}]


def test_extract_by_path_supports_nested_indices_and_wildcard() -> None:
    payload = {
        "choices": [{"message": {"content": "支持 7 天退货"}}],
        "metadata": {
            "retriever_resources": [
                {"content": "规则A", "score": 0.9},
                {"content": "规则B", "score": 0.7},
            ]
        },
    }
    assert extract_by_path(payload, "$.choices[0].message.content") == "支持 7 天退货"
    assert extract_by_path(payload, "metadata.retriever_resources[*].content") == ["规则A", "规则B"]
    assert extract_by_path(payload, "choices[5].message.content") is None


def test_parse_sse_stream_dify_style() -> None:
    sse_body = "\n".join(
        [
            'data: {"event": "message", "answer": "7天内"}',
            "",
            'data: {"event": "message", "answer": "可申请退货"}',
            "",
            'data: {"event": "message_end", "metadata": {"retriever_resources": '
            '[{"content": "7天无理由", "document_id": "doc-1", '
            '"segment_id": "seg-1", "score": 0.88}]}}',
            "",
            "data: [DONE]",
            "",
        ]
    )
    answer, raw_ctx, sample = parse_sse_stream(
        sse_body,
        answer_path="answer",
        contexts_path="metadata.retriever_resources",
    )
    assert answer == "7天内可申请退货"
    assert len(raw_ctx) == 1
    assert raw_ctx[0]["document_id"] == "doc-1"
    assert len(sample) == 3


def test_normalize_contexts_handles_strings_and_custom_map() -> None:
    assert normalize_contexts(["片段一", "  ", "片段二"]) == [
        {
            "document_id": None,
            "chunk_id": None,
            "title": None,
            "content": "片段一",
            "score": None,
            "rank": 1,
            "metadata": {},
        },
        {
            "document_id": None,
            "chunk_id": None,
            "title": None,
            "content": "片段二",
            "score": None,
            "rank": 2,
            "metadata": {},
        },
    ]
    mapped = normalize_contexts(
        [{"q": "自定义正文", "collectionId": "c1", "id": "k1", "score": "0.92"}],
        field_map={"content": "q", "document_id": "collectionId", "chunk_id": "id"},
    )
    assert mapped[0]["content"] == "自定义正文"
    assert mapped[0]["document_id"] == "c1"
    assert mapped[0]["chunk_id"] == "k1"
    assert mapped[0]["score"] == pytest.approx(0.92)


def test_rag_target_url_guard_ssrf_and_query(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RAG_TARGET_ALLOW_HTTP", False)
    monkeypatch.setattr(settings, "RAG_TARGET_ALLOWED_HOSTS", "")
    # 兼容原有 base_url 行为（仍然拒绝 query）
    with pytest.raises(UnsafeUrlError):
        assert_safe_base_url("https://8.8.8.8/v1?x=1")

    # rag target 允许携带 query，但仍拦截 http、内网 IP 与锚点
    assert assert_safe_rag_target_url("https://8.8.8.8/chat?api-version=2025") == (
        "https://8.8.8.8/chat?api-version=2025"
    )
    with pytest.raises(UnsafeUrlError):
        assert_safe_rag_target_url("http://8.8.8.8/chat")
    with pytest.raises(UnsafeUrlError):
        assert_safe_rag_target_url("https://127.0.0.1:8080/chat")
    with pytest.raises(UnsafeUrlError):
        assert_safe_rag_target_url("https://10.0.0.5/chat")

    # 白名单 + 允许 http 时可放行内网联调地址
    monkeypatch.setattr(settings, "RAG_TARGET_ALLOW_HTTP", True)
    monkeypatch.setattr(settings, "RAG_TARGET_ALLOWED_HOSTS", "rag.internal,127.0.0.1")
    assert (
        assert_safe_rag_target_url("http://127.0.0.1:8001/v1/chat")
        == "http://127.0.0.1:8001/v1/chat"
    )


async def test_http_generic_adapter_blackbox_graybox_sse_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "RAG_TARGET_ALLOW_HTTP", False)
    monkeypatch.setattr(settings, "RAG_TARGET_ALLOWED_HOSTS", "mock.rag.local")

    # 1. 黑盒 JSON
    def _blackbox_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-secret"
        body = json.loads(request.content.decode("utf-8"))
        assert body["query"] == "退货政策"
        return httpx.Response(200, json={"data": {"answer": "支持7天无理由"}})

    bb_adapter = HttpGenericRAGAdapter(
        HttpTargetRuntimeConfig(
            endpoint_url="https://mock.rag.local/v1/chat",
            headers={"Authorization": "Bearer test-secret"},
            answer_path="data.answer",
            contexts_path="data.contexts",
        ),
        transport=httpx.MockTransport(_blackbox_handler),
    )
    bb_res = await bb_adapter.query("退货政策")
    await bb_adapter.aclose()
    assert bb_res.answer == "支持7天无理由"
    assert bb_res.contexts == ()
    assert bb_res.context_source == "none"
    assert "retrieved_contexts" in bb_res.missing

    # 2. 灰盒 SSE
    sse_payload = (
        'data: {"answer": "可以退"}\n\n'
        'data: {"answer": "款", "metadata": {"retriever_resources": '
        '[{"content": "支持7天退款", "document_id": "d1", "chunk_id": "c1", "score": 0.95}]}}\n\n'
        "data: [DONE]\n\n"
    )
    gb_adapter = HttpGenericRAGAdapter(
        HttpTargetRuntimeConfig(
            endpoint_url="https://mock.rag.local/v1/stream",
            response_format="sse",
            answer_path="answer",
            contexts_path="metadata.retriever_resources",
        ),
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                content=sse_payload.encode("utf-8"),
                headers={"content-type": "text/event-stream"},
            )
        ),
    )
    gb_res = await gb_adapter.query("能退吗")
    await gb_adapter.aclose()
    assert gb_res.answer == "可以退款"
    assert gb_res.context_source == "external_http"
    assert len(gb_res.contexts) == 1
    assert gb_res.contexts[0].chunk_id == "c1"

    # 3. 拦截重定向与 500 错误
    redir_adapter = HttpGenericRAGAdapter(
        HttpTargetRuntimeConfig(endpoint_url="https://mock.rag.local/redirect", max_retries=0),
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(302, headers={"Location": "http://127.0.0.1"})
        ),
    )
    with pytest.raises(HttpTargetError, match="重定向"):
        await redir_adapter.query("hi")
    await redir_adapter.aclose()

    err_adapter = HttpGenericRAGAdapter(
        HttpTargetRuntimeConfig(endpoint_url="https://mock.rag.local/fail", max_retries=0),
        transport=httpx.MockTransport(lambda _req: httpx.Response(500, text="boom")),
    )
    with pytest.raises(HttpTargetError, match="HTTP 500"):
        await err_adapter.query("hi")
    await err_adapter.aclose()


def test_rag_targets_routes_serialize_snake_case() -> None:
    from fastapi.routing import APIRoute

    from app.api.v1.rag_targets import router

    checked = 0
    for route in router.routes:
        if isinstance(route, APIRoute) and route.response_model is not None:
            assert route.response_model_by_alias is False, f"{route.path} 未设置 snake_case 序列化"
            checked += 1
    assert checked == 7


def test_weknora_preset_parses_live_sse_references_and_final_content() -> None:
    preset = next(item for item in TARGET_PRESETS if item["preset_type"] == "weknora")
    assert preset["response_format"] == "sse"
    assert preset["answer_path"] == "data.final_content"
    assert preset["contexts_path"] == "data.references"

    ref_frame = json.dumps(
        {
            "response_type": "references",
            "content": "",
            "data": {
                "references": [
                    {
                        "id": "chunk-1",
                        "knowledge_id": "kb-doc-1",
                        "knowledge_title": "cs_policy.md",
                        "content": "满 99 元包邮",
                        "score": 0.88,
                    }
                ]
            },
        },
        ensure_ascii=False,
    )
    complete_frame = json.dumps(
        {
            "response_type": "complete",
            "content": "",
            "done": True,
            "data": {"final_content": "订单实付满 99 元即可包邮。"},
        },
        ensure_ascii=False,
    )
    sse_payload = (
        'event:message\ndata:{"response_type":"tool_call",'
        '"content":"Calling tool: knowledge_search"}\n\n'
        f"event:message\ndata:{ref_frame}\n\n"
        f"event:message\ndata:{complete_frame}\n\n"
    )
    answer, raw_contexts, _ = parse_sse_stream(
        sse_payload,
        answer_path=preset["answer_path"],
        contexts_path=preset["contexts_path"],
        sse_event_filter=preset["sse_event_filter"],
    )
    assert answer == "订单实付满 99 元即可包邮。"
    assert "Calling tool" not in (answer or "")
    normalized = normalize_contexts(raw_contexts, preset["context_field_map"])
    assert len(normalized) == 1
    assert normalized[0]["chunk_id"] == "chunk-1"
    assert normalized[0]["document_id"] == "kb-doc-1"
    assert normalized[0]["title"] == "cs_policy.md"
    assert normalized[0]["score"] == pytest.approx(0.88)
