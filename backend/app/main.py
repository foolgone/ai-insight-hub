"""
FastAPI 应用主入口

配置全部来自 app.core.config.settings（事实源），不在本文件写死端口、前缀或域名。
"""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import os
from typing import Any, cast

from fastapi import APIRouter, FastAPI, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1 import router as api_v1_router
from app.composition.tracing import configure_tracing, shutdown_tracing
from app.core import metrics  # noqa: F401  导入即注册 Prometheus 指标
from app.core.config import settings
from app.core.database import dispose_engine
from app.core.errors import (
    aiinsight_exception_handler,
    http_exception_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)
from app.core.exceptions import AIInsightHubException
from app.core.redis import close_redis
from app.core.sentry import init_sentry
from app.middleware.degradation_middleware import DegradationMiddleware
from app.middleware.http_metrics import HttpMetricsMiddleware
from app.middleware.rate_limit import RateLimitMiddleware
from app.services import embedding_service
from app.utils.logger import setup_logging

# 结构化日志（Loguru）：启动即落文件日志（B-202）
setup_logging()

# 错误追踪（T7）：SENTRY_DSN 为空时 no-op
init_sentry()

# 业务 API 路由（基础路径由配置决定，默认 /api/v1）
api_router = APIRouter(prefix=settings.API_V1_PREFIX, tags=["system"])


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """应用生命周期（P1-6）：停机时平滑释放数据库连接池、Redis 连接与多进程指标分片。"""
    configure_tracing()
    yield
    await shutdown_tracing()
    await dispose_engine()
    await close_redis()
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        from prometheus_client import multiprocess

        multiprocess.mark_process_dead(os.getpid())


app = FastAPI(
    title=f"{settings.APP_NAME} API",
    description="AI 驱动的智能对话数据分析平台",
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

# 成本降级（B-316：STOPPED 返回 429，响应头 X-Cost-*；D-09 只告警不切模型）
app.add_middleware(DegradationMiddleware)

# 限流（B-211：Redis 固定窗口，60 请求/分钟，超限 429 + X-RateLimit-*）
app.add_middleware(RateLimitMiddleware)

# HTTP RED 指标（P1-19：纯 ASGI，覆盖 429/5xx，位于 CORS 内层）
app.add_middleware(HttpMetricsMiddleware)

# CORS 配置必须在最外层（FastAPI LIFO：最后注册 = 最先执行），
# 确保限流/降级中间件返回 429 时仍携带 CORS 头（P1-1）。
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 统一错误响应（B-201：所有失败均为 {"error": {"code", "message", "details"?}}）
# Note：Starlette 的类型签名要求 handler 接收 Exception 基类，具体异常类型的 handler
# 在运行时是合法的（按注册类型分派），这里用 cast 表达该约定。
app.add_exception_handler(AIInsightHubException, aiinsight_exception_handler)
app.add_exception_handler(RequestValidationError, cast(Any, validation_exception_handler))
app.add_exception_handler(StarletteHTTPException, cast(Any, http_exception_handler))
app.add_exception_handler(Exception, unhandled_exception_handler)


@app.get("/")
async def root():
    """根路径"""
    return {
        "message": f"Welcome to {settings.APP_NAME} API",
        "version": settings.APP_VERSION,
        "docs": "/docs",
    }


@app.get("/health")
async def health_check():
    """健康检查（含 embedding 模型就绪状态，不触发模型加载）"""
    return {
        "status": "healthy",
        "service": "ai-insight-hub-api",
        "version": settings.APP_VERSION,
        "embedding": embedding_service.model_status(),
    }


@api_router.get("/health")
async def api_health_check():
    """健康检查（业务前缀下，默认 /api/v1/health）"""
    return {
        "status": "healthy",
        "service": "ai-insight-hub-api",
        "version": settings.APP_VERSION,
        "embedding": embedding_service.model_status(),
    }


api_router.include_router(api_v1_router)

app.include_router(api_router)


# Prometheus 指标端点（自建可观测方案：Loguru + DB 调用记录 + Prometheus，支持多进程聚合）
if settings.PROMETHEUS_ENABLED:

    @app.get(settings.METRICS_PATH, include_in_schema=False)
    async def prometheus_metrics() -> Response:
        """Prometheus 抓取端点（固定路径，支持 PROMETHEUS_MULTIPROC_DIR 多进程聚合）。"""
        payload, content_type = metrics.render_prometheus_metrics()
        return Response(content=payload, media_type=content_type)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
