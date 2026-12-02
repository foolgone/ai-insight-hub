"""纯 ASGI HTTP RED 指标中间件（P1-19）。

使用纯 ASGI 接口而非 BaseHTTPMiddleware，避免对 SSE / 流式响应引入额外缓冲开销；
仅使用匹配到的 FastAPI 路由模板（如 ``/api/v1/datasources/{datasource_id}``）作为 ``path`` 标签，
未匹配路径统一归为 ``unmatched``，防止随机 URL 造成 Prometheus 高基数爆炸。
"""
from __future__ import annotations

import time
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings
from app.core.metrics import record_http_request


class HttpMetricsMiddleware:
    """采集所有 HTTP 请求的 Rate / Errors / Duration 指标。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        raw_path = scope.get("path", "")
        method = scope.get("method", "GET")
        if raw_path == settings.METRICS_PATH or method == "OPTIONS":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        status_code = 500

        async def _send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 500))
            await send(message)

        try:
            await self.app(scope, receive, _send_wrapper)
        finally:
            route: Any = scope.get("route")
            route_path = getattr(route, "path", None)
            label_path = str(route_path) if route_path else "unmatched"
            record_http_request(
                method=method,
                path=label_path,
                status_code=status_code,
                duration_seconds=time.perf_counter() - started,
            )


__all__ = ["HttpMetricsMiddleware"]
