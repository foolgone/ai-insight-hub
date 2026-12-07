"""轻量全链路追踪纯核心工具（Phase 3A）。

设计约束（AGENTS.md 分层规则）：
- 本模块处于最内层 ``app.core``：**严禁** import ``app.ports``、SQLAlchemy、``httpx``；
- 提供 ``contextvars`` 链路传播、分级留存判定、16KB UTF-8 安全截断、PII/密钥正则脱敏；
- 默认 Recorder 持有者以 ``Any`` 存取，由组合根 ``app.composition.tracing`` 在启动期装配。
"""
from __future__ import annotations

import json
import random
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from app.core.config import settings

# --------------------------------------------------------------------------- 脱敏正则
_KEY_PATTERNS: tuple[re.Pattern[str], ...] = (
    # OpenAI / Anthropic / DeepSeek / WeKnora 等 sk- 前缀 Key
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    # Bearer token
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{12,}=*"),
    # key/token/secret/password URL 参数或 JSON 键值对
    re.compile(
        r'(?i)(["\']?(?:api[_-]?key|access[_-]?token|secret|password|authorization)'
        r'["\']?\s*[:=]\s*["\']?)([^"\'\s,&}]{6,})(["\']?)'
    ),
)
_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_CN_MOBILE_RE = re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)")
_CN_ID_CARD_RE = re.compile(r"(?<!\d)(\d{4})\d{10}(\d{3}[\dXx])(?!\d)")


def now_utc_naive() -> datetime:
    """统一无时区 UTC 时间戳（与 PostgreSQL TIMESTAMP 对齐）。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_span_id() -> str:
    """生成 16 位十六进制 Span ID。"""
    return uuid.uuid4().hex[:16]


def redact_sensitive(text: str) -> str:
    """脱敏 API Key、Bearer Token、手机号、邮箱与身份证号。"""
    if not text:
        return text
    out = _KEY_PATTERNS[0].sub("[REDACTED_KEY]", text)
    out = _KEY_PATTERNS[1].sub("Bearer [REDACTED_TOKEN]", out)
    out = _KEY_PATTERNS[2].sub(r"\1[REDACTED]\3", out)
    out = _EMAIL_RE.sub(r"\1***\2", out)
    out = _CN_MOBILE_RE.sub(r"\1****\2", out)
    out = _CN_ID_CARD_RE.sub(r"\1**********\2", out)
    return out


def truncate_utf8(text: str, max_bytes: int | None = None) -> tuple[str, bool]:
    """按 UTF-8 字节上限安全截断字符串，返回 (结果, 是否截断)。"""
    limit = max_bytes if max_bytes is not None else settings.OBSERVABILITY_MAX_PAYLOAD_BYTES
    if limit <= 0:
        return "", bool(text)
    encoded = text.encode("utf-8")
    if len(encoded) <= limit:
        return text, False
    marker = "...[TRUNCATED]"
    marker_bytes = len(marker.encode("utf-8"))
    target = max(limit - marker_bytes, 0)
    cut = encoded[:target].decode("utf-8", errors="ignore")
    return f"{cut}{marker}", True


def prepare_payload(
    value: Any, *, capture: bool = True, max_bytes: int | None = None
) -> tuple[str | None, bool]:
    """序列化、脱敏并按上限截断载荷；不采集时返回 (None, False)。"""
    if not capture or value is None:
        return None, False
    if isinstance(value, str):
        raw = value
    else:
        try:
            raw = json.dumps(value, ensure_ascii=False, default=str)
        except Exception:  # noqa: BLE001 - 兜底转字符串
            raw = str(value)
    redacted = redact_sensitive(raw)
    return truncate_utf8(redacted, max_bytes=max_bytes)


def should_capture_payload(
    *,
    span_kind: str,
    agent_name: str | None,
    status: str,
    duration_ms: int,
    sample_rate: float | None = None,
    slow_ms: int | None = None,
) -> bool:
    """分级留存策略：
    1. 在线 / 离线 RAG（retrieval / rag.* / rag_judge）100% 留存；
    2. 失败（error / cancelled）或慢调用 100% 留存；
    3. 其余批处理按采样率抽样（默认 10%）。
    """
    if status != "ok":
        return True
    slow_threshold = slow_ms if slow_ms is not None else settings.OBSERVABILITY_SLOW_SPAN_MS
    if duration_ms >= slow_threshold:
        return True
    if span_kind == "retrieval" or (agent_name and agent_name.startswith("rag")):
        return True
    rate = (
        sample_rate if sample_rate is not None else settings.OBSERVABILITY_BATCH_PAYLOAD_SAMPLE_RATE
    )
    if rate >= 1.0:
        return True
    if rate <= 0.0:
        return False
    return random.random() < rate


# --------------------------------------------------------------------------- Span 数据结构 & Context
@dataclass(slots=True)
class SpanData:
    """不可变/轻量传输用 Span 载体，对应 ``agent_spans`` 表行。"""

    trace_id: uuid.UUID
    span_id: str
    span_kind: str
    name: str
    started_at: datetime
    ended_at: datetime
    duration_ms: int
    status: str = "ok"
    parent_span_id: str | None = None
    task_id: uuid.UUID | None = None
    rag_trace_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    datasource_id: uuid.UUID | None = None
    agent_name: str | None = None
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = Decimal("0")
    attributes: dict[str, Any] = field(default_factory=dict)
    input_payload: str | None = None
    output_payload: str | None = None
    payload_captured: bool = False
    payload_truncated: bool = False
    error_type: str | None = None
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class TraceContext:
    """当前异步协程上下文中的激活链路指针。"""

    trace_id: uuid.UUID
    parent_span_id: str | None = None
    task_id: uuid.UUID | None = None
    rag_trace_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    datasource_id: uuid.UUID | None = None


_TRACE_CTX: ContextVar[TraceContext | None] = ContextVar("aiinsight_trace_ctx", default=None)
_DEFAULT_RECORDER: Any | None = None


def current_trace_context() -> TraceContext | None:
    """读取当前上下文中的链路信息（无则返回 None）。"""
    return _TRACE_CTX.get()


def set_default_span_recorder(recorder: Any | None) -> None:
    """由组合根在应用/Worker 启动时注册全局 Span 记录器。"""
    global _DEFAULT_RECORDER
    _DEFAULT_RECORDER = recorder


def get_default_span_recorder() -> Any | None:
    """获取全局 Span 记录器；未开启或测试隔离时可为 None。"""
    return _DEFAULT_RECORDER


_UNSET = object()


@contextmanager
def trace_scope(
    *,
    trace_id: uuid.UUID | None = None,
    span_id: str | None = None,
    task_id: uuid.UUID | None | object = _UNSET,
    rag_trace_id: uuid.UUID | None | object = _UNSET,
    user_id: uuid.UUID | None | object = _UNSET,
    datasource_id: uuid.UUID | None | object = _UNSET,
) -> Iterator[TraceContext]:
    """进入子链路上下文；退出时自动恢复上一级上下文。"""
    parent = _TRACE_CTX.get()
    resolved_trace_id = trace_id or (parent.trace_id if parent else uuid.uuid4())
    resolved_span_id = span_id if span_id is not None else new_span_id()
    ctx = TraceContext(
        trace_id=resolved_trace_id,
        parent_span_id=resolved_span_id,
        task_id=(
            parent.task_id
            if task_id is _UNSET and parent
            else (None if task_id is _UNSET else task_id)  # type: ignore[arg-type]
        ),
        rag_trace_id=(
            parent.rag_trace_id
            if rag_trace_id is _UNSET and parent
            else (None if rag_trace_id is _UNSET else rag_trace_id)  # type: ignore[arg-type]
        ),
        user_id=(
            parent.user_id
            if user_id is _UNSET and parent
            else (None if user_id is _UNSET else user_id)  # type: ignore[arg-type]
        ),
        datasource_id=(
            parent.datasource_id
            if datasource_id is _UNSET and parent
            else (None if datasource_id is _UNSET else datasource_id)  # type: ignore[arg-type]
        ),
    )
    token = _TRACE_CTX.set(ctx)
    try:
        yield ctx
    finally:
        _TRACE_CTX.reset(token)


async def emit_span_safe(span: SpanData) -> None:
    """安全调用默认 Recorder 记录单条 Span（无 Recorder 或失败时静默返回）。"""
    recorder = get_default_span_recorder()
    if recorder is None:
        return
    try:
        await recorder.record_span(span)
    except Exception:  # noqa: BLE001
        pass


async def record_workflow_span(
    *,
    ctx: TraceContext | None,
    trace_id: uuid.UUID,
    span_id: str,
    parent_span_id: str | None,
    span_kind: str,
    name: str,
    started_at: datetime,
    duration_ms: int,
    status: str = "ok",
    attributes: dict[str, Any] | None = None,
    error_type: str | None = None,
    error_message: str | None = None,
) -> None:
    """工作流/步骤轻量埋点辅助（保持 workflow.py 精简）。"""
    if get_default_span_recorder() is None:
        return
    await emit_span_safe(
        SpanData(
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id=parent_span_id,
            task_id=ctx.task_id if ctx else None,
            user_id=ctx.user_id if ctx else None,
            span_kind=span_kind,
            name=name,
            agent_name="workflow",
            status=status,
            started_at=started_at,
            ended_at=now_utc_naive(),
            duration_ms=max(int(duration_ms), 0),
            attributes=attributes or {},
            error_type=error_type,
            error_message=redact_sensitive(error_message)[:2000] if error_message else None,
        )
    )


__all__ = [
    "SpanData",
    "TraceContext",
    "current_trace_context",
    "emit_span_safe",
    "get_default_span_recorder",
    "new_span_id",
    "now_utc_naive",
    "prepare_payload",
    "record_workflow_span",
    "new_span_id",
    "now_utc_naive",
    "prepare_payload",
    "redact_sensitive",
    "set_default_span_recorder",
    "should_capture_payload",
    "trace_scope",
    "truncate_utf8",
]
