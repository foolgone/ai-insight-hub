"""通用第三方 RAG HTTP 适配器（Phase 4 1A）。

实现 ``RAGPort`` 契约：
- 每次调用前校验 URL 防 SSRF（``assert_safe_rag_target_url_async``），且禁止自动跟随重定向；
- 支持 JSON 与 SSE 流式响应聚合，容错抽取 ``answer`` 与可选 ``contexts``；
- 若成功提取非空 ``contexts``，记录 ``context_source="external_http"``；
  否则诚实标注 ``context_source="none"`` 与 ``missing=("retrieved_contexts",)``。
"""
from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.application.http_target_parser import (
    extract_by_path,
    normalize_contexts,
    parse_sse_stream,
    render_request_template,
)
from app.core.url_guard import UnsafeUrlError, assert_safe_rag_target_url_async
from app.ports.rag import ContextSource, RAGResult, RetrievedContext

_RETRY_STATUS = {429, 502, 503, 504}
_MAX_RAW_PREVIEW_CHARS = 16000


class HttpTargetError(RuntimeError):
    """通用 HTTP Target 调用、校验或解析失败。"""

    def __init__(self, message: str, *, http_status: int | None = None, raw_preview: Any = None):
        super().__init__(message)
        self.http_status = http_status
        self.raw_preview = raw_preview


@dataclass(frozen=True)
class HttpTargetRuntimeConfig:
    """运行期目标配置（已解密 Headers 仅在内存使用，严禁持久化）。"""

    endpoint_url: str
    http_method: str = "POST"
    headers: Mapping[str, str] = field(default_factory=dict)
    request_template: Mapping[str, Any] = field(default_factory=lambda: {"query": "{{query}}"})
    response_format: str = "json"
    answer_path: str = "answer"
    contexts_path: str | None = None
    context_field_map: Mapping[str, Any] = field(default_factory=dict)
    sse_event_filter: str | None = None
    timeout_seconds: float = 30.0
    max_retries: int = 1
    target_id: str | None = None
    target_name: str | None = None
    preset_type: str = "custom"


def _truncate_text(text: str, limit: int = _MAX_RAW_PREVIEW_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "...[TRUNCATED]"


def _safe_raw_preview(data: Any) -> Any:
    if data is None:
        return None
    if isinstance(data, str):
        return _truncate_text(data)
    try:
        encoded = json.dumps(data, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return _truncate_text(str(data))
    if len(encoded) <= _MAX_RAW_PREVIEW_CHARS:
        return data
    return {"truncated": True, "preview": _truncate_text(encoded)}


class HttpGenericRAGAdapter:
    """通用第三方 RAG HTTP 适配器（实现 ``RAGPort``）。"""

    name = "http_target"

    def __init__(
        self,
        config: HttpTargetRuntimeConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.runtime_config = config
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=float(config.timeout_seconds),
            follow_redirects=False,
            transport=transport,
        )
        self.last_http_status: int | None = None
        self.last_raw_preview: Any = None

    async def _send_with_retry(
        self,
        *,
        method: str,
        url: str,
        headers: dict[str, str],
        payload: Any,
    ) -> httpx.Response:
        attempts = max(0, int(self.runtime_config.max_retries)) + 1
        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                if method == "GET":
                    params = (
                        {
                            str(k): (
                                json.dumps(v, ensure_ascii=False)
                                if isinstance(v, (dict, list))
                                else str(v)
                            )
                            for k, v in payload.items()
                            if v is not None
                        }
                        if isinstance(payload, Mapping)
                        else None
                    )
                    resp = await self._client.get(url, headers=headers, params=params)
                else:
                    resp = await self._client.post(url, headers=headers, json=payload)

                if 300 <= resp.status_code < 400:
                    raise HttpTargetError(
                        f"外部目标返回重定向 HTTP {resp.status_code}，出于 SSRF 安全策略已拦截",
                        http_status=resp.status_code,
                    )
                if resp.status_code in _RETRY_STATUS and attempt < attempts:
                    await asyncio.sleep(min(0.5 * attempt, 2.0))
                    continue
                return resp
            except HttpTargetError:
                raise
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt < attempts:
                    await asyncio.sleep(min(0.5 * attempt, 2.0))
                    continue
                raise HttpTargetError(f"外部 HTTP 请求失败: {type(exc).__name__}: {exc}") from exc
        raise HttpTargetError(f"外部 HTTP 请求失败: {last_exc}")

    async def query(self, query: str, *, config: Mapping[str, Any] | None = None) -> RAGResult:
        started = time.perf_counter()
        self.last_http_status = None
        self.last_raw_preview = None

        try:
            safe_url = await assert_safe_rag_target_url_async(self.runtime_config.endpoint_url)
        except UnsafeUrlError as exc:
            raise HttpTargetError(f"目标地址安全校验失败: {exc}") from exc

        req_cfg = dict(config or {})
        top_k = int(req_cfg.get("top_k") or 5)
        history = req_cfg.get("history")
        rendered = render_request_template(
            self.runtime_config.request_template,
            query=query,
            top_k=top_k,
            history=history if isinstance(history, list) else None,
        )
        headers = {str(k): str(v) for k, v in (self.runtime_config.headers or {}).items()}
        method = (self.runtime_config.http_method or "POST").upper()

        resp = await self._send_with_retry(
            method=method,
            url=safe_url,
            headers=headers,
            payload=rendered,
        )
        self.last_http_status = resp.status_code
        latency_ms = int((time.perf_counter() - started) * 1000)

        if resp.status_code >= 400:
            preview = _truncate_text(resp.text or "", 1000)
            self.last_raw_preview = preview
            raise HttpTargetError(
                f"外部目标返回错误状态 HTTP {resp.status_code}: {preview[:200]}",
                http_status=resp.status_code,
                raw_preview=preview,
            )

        answer_text: str | None = None
        raw_contexts: Any = None
        raw_preview: Any = None

        fmt = (self.runtime_config.response_format or "json").lower()
        content_type = (resp.headers.get("content-type") or "").lower()
        if fmt == "sse" or "text/event-stream" in content_type:
            raw_text = resp.text or ""
            answer_text, raw_contexts, events_sample = parse_sse_stream(
                raw_text,
                answer_path=self.runtime_config.answer_path,
                contexts_path=self.runtime_config.contexts_path,
                sse_event_filter=self.runtime_config.sse_event_filter,
            )
            raw_preview = {
                "format": "sse",
                "events_sample": events_sample,
                "text_preview": _truncate_text(raw_text, 4000),
            }
        else:
            try:
                parsed = resp.json()
            except ValueError as exc:
                preview = _truncate_text(resp.text or "", 1000)
                self.last_raw_preview = preview
                raise HttpTargetError(
                    f"外部目标响应不是合法 JSON: {exc}",
                    http_status=resp.status_code,
                    raw_preview=preview,
                ) from exc
            raw_preview = _safe_raw_preview(parsed)
            extracted_answer = extract_by_path(parsed, self.runtime_config.answer_path)
            if isinstance(extracted_answer, str):
                answer_text = extracted_answer.strip() or None
            elif extracted_answer is not None:
                answer_text = str(extracted_answer).strip() or None
            if self.runtime_config.contexts_path:
                raw_contexts = extract_by_path(parsed, self.runtime_config.contexts_path)

        self.last_raw_preview = raw_preview
        if not answer_text:
            raise HttpTargetError(
                f"未能从响应路径 {self.runtime_config.answer_path!r} 提取到有效 answer",
                http_status=resp.status_code,
                raw_preview=raw_preview,
            )

        normalized_list = normalize_contexts(
            raw_contexts,
            field_map=self.runtime_config.context_field_map,
        )
        contexts = tuple(
            RetrievedContext(
                content=item["content"],
                document_id=item.get("document_id"),
                chunk_id=item.get("chunk_id"),
                title=item.get("title"),
                score=item.get("score"),
                rank=item.get("rank"),
                metadata=item.get("metadata") or {},
            )
            for item in normalized_list
        )
        has_contexts = bool(contexts)
        context_source: ContextSource = "external_http" if has_contexts else "none"
        missing = ("token_usage",) if has_contexts else ("retrieved_contexts", "token_usage")

        return RAGResult(
            query=query,
            mode="query",
            contexts=contexts,
            latency_ms=latency_ms,
            context_source=context_source,
            answer=answer_text,
            retrieval_config={
                "target_id": self.runtime_config.target_id,
                "target_name": self.runtime_config.target_name,
                "preset_type": self.runtime_config.preset_type,
                "response_format": self.runtime_config.response_format,
            },
            raw=raw_preview,
            missing=missing,
        )

    async def retrieve(self, query: str, *, config: Mapping[str, Any] | None = None) -> RAGResult:
        del query, config
        raise HttpTargetError("通用 HTTP Target 仅支持端到端 query 模式")

    async def health_check(self) -> bool:
        try:
            await assert_safe_rag_target_url_async(self.runtime_config.endpoint_url)
            return True
        except UnsafeUrlError:
            return False

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()


__all__ = ["HttpGenericRAGAdapter", "HttpTargetError", "HttpTargetRuntimeConfig"]
