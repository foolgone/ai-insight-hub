"""限流中间件（API 设计 §1.1、§12.3）。

- 固定窗口：Redis 计数 ``ratelimit:{client}:{window}``，窗口 60s；
- 超限返回 429 + ``X-RateLimit-*`` / ``Retry-After`` 头；
- 探活/文档/指标端点豁免（避免监控被限流）。
"""
from __future__ import annotations

import ipaddress
import time

from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import settings
from app.core.errors import ErrorCode, error_payload
from app.core.redis import get_redis

EXEMPT_PATHS = {"/health", "/metrics", "/docs", "/openapi.json", "/redoc"}

_ATOMIC_INCR_LUA = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
return current
"""


_TRUSTED_PROXY_NETWORKS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
)


def _is_trusted_proxy(host: str | None) -> bool:
    """仅信任内网 RFC1918 / 回环代理（Nginx / Docker 网段）写入的转发头（P1-8）。"""
    if not host:
        return False
    if host in ("testclient", "localhost"):
        return True
    try:
        addr = ipaddress.ip_address(host)
        return any(addr in net for net in _TRUSTED_PROXY_NETWORKS)
    except ValueError:
        return False


def _client_ip(request: Request) -> str:
    """取真实客户端 IP：仅在来源为可信代理时采信 X-Real-IP / X-Forwarded-For 最右非代理 IP，防伪造绕过。"""
    socket_host = request.client.host if request.client else None
    if _is_trusted_proxy(socket_host):
        real_ip = request.headers.get("x-real-ip")
        if real_ip and real_ip.strip():
            return real_ip.strip()
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            # 从右向左跳过内网可信代理跳点，取最右首个非代理 IP（既防客户端伪造最左值，又兼容多级反代）
            parts = [item.strip() for item in forwarded.split(",") if item.strip()]
            for hop in reversed(parts):
                if not _is_trusted_proxy(hop):
                    return hop
            if parts:
                return parts[0]
    return socket_host or "unknown"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """基于 Redis 的固定窗口限流（原子 Lua 计数 + Redis 异常 Fail-Open）。"""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if (
            not settings.RATE_LIMIT_ENABLED
            or request.method == "OPTIONS"
            or request.url.path in EXEMPT_PATHS
        ):
            return await call_next(request)

        client = _client_ip(request)
        window = int(time.time() // 60)
        key = f"ratelimit:{client}:{window}"
        try:
            redis = get_redis()
            if hasattr(redis, "eval"):
                count = int(await redis.eval(_ATOMIC_INCR_LUA, 1, key, 60))
            else:
                count = int(await redis.incr(key))
                if count == 1:
                    await redis.expire(key, 60)
        except Exception as exc:  # noqa: BLE001 - Redis 抖动 Fail-Open，避免全站 500
            logger.warning("rate limit redis unavailable, failing open: {}", exc)
            return await call_next(request)

        limit = settings.RATE_LIMIT_PER_MINUTE
        reset_at = (window + 1) * 60
        headers = {
            "X-RateLimit-Limit": str(limit),
            "X-RateLimit-Remaining": str(max(0, limit - count)),
            "X-RateLimit-Reset": str(reset_at),
        }

        if count > limit:
            headers["Retry-After"] = str(max(1, reset_at - int(time.time())))
            return JSONResponse(
                status_code=429,
                content=error_payload(ErrorCode.RATE_LIMIT_EXCEEDED, "Too many requests"),
                headers=headers,
            )

        response = await call_next(request)
        for name, value in headers.items():
            response.headers[name] = value
        return response


__all__ = ["EXEMPT_PATHS", "RateLimitMiddleware"]
