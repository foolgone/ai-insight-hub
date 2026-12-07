"""轻量 OTLP/HTTP JSON 异步导出器（Phase 3A）。

护栏（适配 2 核 1.9 GB 云端环境）：
- 禁止引入重型 ``opentelemetry-sdk`` / ``grpcio``，直接复用项目既有 ``httpx``；
- ``OTEL_EXPORTER_OTLP_ENDPOINT`` 为空时零开销直接短路；
- 内置有界队列（默认 ``max_queue_size=500``），满队列直接丢弃并计数告警，防止内存泄漏。
"""
from __future__ import annotations

import json
from collections import deque
from datetime import datetime
from typing import Any

import httpx
from loguru import logger

from app.core.config import settings
from app.core.tracing import SpanData


def _parse_headers(raw: str) -> dict[str, str]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if not raw:
        return headers
    for pair in raw.split(","):
        if "=" not in pair:
            continue
        key, value = pair.split("=", 1)
        k = key.strip()
        v = value.strip()
        if k:
            headers[k] = v
    return headers


def _to_unix_nano(dt: datetime) -> str:
    return str(int(dt.timestamp() * 1_000_000_000))


def _otel_attr_value(val: Any) -> dict[str, Any]:
    if isinstance(val, bool):
        return {"boolValue": val}
    if isinstance(val, int):
        return {"intValue": str(val)}
    if isinstance(val, float):
        return {"doubleValue": val}
    if isinstance(val, (dict, list)):
        return {"stringValue": json.dumps(val, ensure_ascii=False, default=str)}
    return {"stringValue": str(val)}


def build_otlp_payload(spans: list[SpanData], *, service_name: str) -> dict[str, Any]:
    """将内部 SpanData 列表序列化为标准 OTLP/HTTP JSON ``resourceSpans``。"""
    otlp_spans: list[dict[str, Any]] = []
    for span in spans:
        attrs: list[dict[str, Any]] = [
            {"key": k, "value": _otel_attr_value(v)}
            for k, v in (span.attributes or {}).items()
            if v is not None
        ]
        attrs.append({"key": "ai.span.kind", "value": {"stringValue": span.span_kind}})
        if span.agent_name:
            attrs.append({"key": "gen_ai.agent.name", "value": {"stringValue": span.agent_name}})
        if span.model:
            attrs.append({"key": "gen_ai.request.model", "value": {"stringValue": span.model}})
        if span.rag_trace_id:
            attrs.append({"key": "rag.trace_id", "value": {"stringValue": str(span.rag_trace_id)}})

        item: dict[str, Any] = {
            "traceId": span.trace_id.hex,
            "spanId": span.span_id.ljust(16, "0")[:16],
            "name": span.name,
            "kind": 3 if span.span_kind in ("llm", "retrieval", "tool") else 1,
            "startTimeUnixNano": _to_unix_nano(span.started_at),
            "endTimeUnixNano": _to_unix_nano(span.ended_at),
            "attributes": attrs,
            "status": {
                "code": 2 if span.status == "error" else 1,
                **({"message": span.error_message} if span.error_message else {}),
            },
        }
        if span.parent_span_id:
            item["parentSpanId"] = span.parent_span_id.ljust(16, "0")[:16]
        otlp_spans.append(item)

    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": service_name}},
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "ai-insight-hub.tracing", "version": "1.0.0"},
                        "spans": otlp_spans,
                    }
                ],
            }
        ]
    }


class OtlpSpanExporter:
    """基于 ``httpx`` 与有界队列的可选 OTLP/HTTP JSON Exporter。"""

    def __init__(
        self,
        *,
        endpoint: str | None = None,
        headers: str | None = None,
        service_name: str | None = None,
        max_queue_size: int = 500,
        batch_size: int = 20,
        timeout_seconds: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._endpoint = (
            settings.OTEL_EXPORTER_OTLP_ENDPOINT if endpoint is None else endpoint
        ).strip()
        raw_headers = settings.OTEL_EXPORTER_OTLP_HEADERS if headers is None else headers
        self._headers = _parse_headers(raw_headers)
        self._service_name = (
            service_name or settings.OTEL_SERVICE_NAME or "ai-insight-hub"
        ).strip()
        self._max_queue_size = max(int(max_queue_size), 1)
        self._batch_size = max(int(batch_size), 1)
        self._timeout = timeout_seconds
        self._transport = transport
        self._queue: deque[SpanData] = deque()
        self.dropped_count: int = 0
        self.exported_count: int = 0

    @property
    def enabled(self) -> bool:
        return bool(self._endpoint)

    @property
    def queue_size(self) -> int:
        return len(self._queue)

    async def record_span(self, span: SpanData) -> None:
        if not self.enabled:
            return
        if len(self._queue) >= self._max_queue_size:
            self.dropped_count += 1
            logger.warning(
                "otlp span queue full max={} dropped_total={}",
                self._max_queue_size,
                self.dropped_count,
            )
            return
        self._queue.append(span)
        if len(self._queue) >= self._batch_size:
            await self.flush()

    async def flush(self) -> None:
        if not self.enabled or not self._queue:
            return
        batch = list(self._queue)
        self._queue.clear()
        payload = build_otlp_payload(batch, service_name=self._service_name)
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                response = await client.post(self._endpoint, headers=self._headers, json=payload)
                response.raise_for_status()
            self.exported_count += len(batch)
        except Exception as exc:  # noqa: BLE001 - 外部 OTLP 故障不得阻塞或泄露内存
            self.dropped_count += len(batch)
            logger.warning(
                "otlp export failed dropped={} endpoint={} error={}",
                len(batch),
                self._endpoint,
                f"{type(exc).__name__}: {exc}",
            )


__all__ = ["OtlpSpanExporter", "build_otlp_payload"]
