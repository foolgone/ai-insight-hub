"""降级中间件（B-316；06-成本超限降级策略 §3.4）。

- 已认证请求：按当日成本判定等级，响应头写 ``X-Cost-Usage`` / ``X-Cost-Status`` / ``X-Cost-Reset``；
- ``STOPPED``：直接返回 429（``INSUFFICIENT_CREDITS``），不进入业务处理（禁止抛 HTTPException）；
- 豁免路径：``/health``、``/metrics``、``/docs``、``/openapi.json``、``/redoc``；
- 未携带 Bearer Token 的请求跳过成本判定（由后续鉴权返回 401），避免匿名请求查库。

D-09：``DEGRADED_LLM_MODEL`` 留空时只降级告警、不切换模型（模型选择不在中间件里做）。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.degradation import DegradationLevel, level_for_ratio
from app.agents.degradation_manager import DegradationManager
from app.core.errors import ErrorCode, error_payload
from app.core.redis import get_redis
from app.core.security import decode_token

EXEMPT_PATHS = {
    "/health",
    f"{settings.API_V1_PREFIX}/health",
    "/metrics",
    "/docs",
    "/openapi.json",
    "/redoc",
}
COST_RATIO_CACHE_TTL_SECONDS = 30
# 控制面路径在 STOPPED 状态下仍必须放行，避免用户无法登出或配置自己的 BYOK Key 解锁（P1-2）
CONTROL_PLANE_PREFIXES = (
    f"{settings.API_V1_PREFIX}/auth/",
    f"{settings.API_V1_PREFIX}/me/",
    f"{settings.API_V1_PREFIX}/users/me",
)


def _user_id_from_request(request: Request) -> uuid.UUID | None:
    header = request.headers.get("authorization")
    if not header or not header.lower().startswith("bearer "):
        return None
    token = header.split(" ", 1)[1].strip()
    try:
        payload = decode_token(token, "access")
        return uuid.UUID(str(payload["sub"]))
    except Exception:  # noqa: BLE001 - 未认证/无效 token 交给后续鉴权处理
        return None


def _cost_headers(level: DegradationLevel, ratio: float) -> dict[str, str]:
    tomorrow = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) + timedelta(days=1)
    return {
        "X-Cost-Usage": f"{ratio * 100:.2f}%",
        "X-Cost-Status": level.value,
        "X-Cost-Reset": str(int(tomorrow.timestamp())),
    }


async def _cached_cost_ratio(user_id: uuid.UUID) -> float:
    """优先读 Redis 30s 缓存，未命中再查 DB，避免每个请求都聚合 llm_calls（P1-2）。"""
    cache_key = f"cost_ratio:{user_id}"
    try:
        redis = get_redis()
        cached = await redis.get(cache_key)
        if cached is not None:
            return float(cached)
    except Exception as exc:  # noqa: BLE001 - 缓存不可用时回退 DB
        logger.debug("cost ratio cache read skipped: {}", exc)

    async with SessionLocal() as session:
        ratio = await DegradationManager(session).get_cost_ratio(user_id=user_id)

    try:
        redis = get_redis()
        await redis.set(cache_key, str(ratio), ex=COST_RATIO_CACHE_TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001
        logger.debug("cost ratio cache write skipped: {}", exc)
    return ratio


def _is_control_plane(path: str) -> bool:
    return any(path.startswith(prefix) for prefix in CONTROL_PLANE_PREFIXES)


class DegradationMiddleware(BaseHTTPMiddleware):
    """按当日成本做请求级降级拦截。"""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method == "OPTIONS" or request.url.path in EXEMPT_PATHS:
            return await call_next(request)

        user_id = _user_id_from_request(request)
        if user_id is None:
            return await call_next(request)

        ratio = await _cached_cost_ratio(user_id)
        level = level_for_ratio(ratio)
        headers = _cost_headers(level, ratio)

        if DegradationManager.is_service_stopped(level) and not _is_control_plane(request.url.path):
            headers["Retry-After"] = "3600"
            return JSONResponse(
                status_code=429,
                content=error_payload(
                    ErrorCode.INSUFFICIENT_CREDITS,
                    "Daily cost limit reached; AI features are temporarily disabled",
                ),
                headers=headers,
            )

        response = await call_next(request)
        for name, value in headers.items():
            response.headers[name] = value
        return response


__all__ = ["EXEMPT_PATHS", "DegradationMiddleware"]
