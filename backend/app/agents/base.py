"""Agent 基座（B-310；Agent 详细设计 §1.2 —— 框架无关版，ADR-001）。

对外契约（保持不变）：
- ``AgentConfig`` / ``AgentResult`` / ``AgentError`` 异常树；
- ``BaseAgent(config).invoke(input_data, ...) -> AgentResult``；
- 5 个抽象方法：``_init_tools`` / ``_load_prompt`` / ``_create_agent`` /
  ``_validate_input`` / ``_validate_output``。

``invoke`` 流水线：
输入校验 → 降级判定（STOPPED 拒绝）→ 重试 + 超时（``async_retry``）→
结构化输出（可选 ``output_schema``）→ 输出校验 → 成本/指标落库 → 返回 ``AgentResult``。
异常一律收敛为 ``AgentResult(success=False)``，不向调用方抛出（D-01）。
"""
from __future__ import annotations

import re
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.guards import neutralize_payload
from app.core.config import settings
from app.agents.degradation_manager import DegradationManager
from app.core.cost_tracker import compute_cost
from app.core.degradation import DegradationLevel
from app.repositories.cost_tracker import CostTracker
from app.core.exceptions import LLMCredentialInvalidError, LLMCredentialNotConfiguredError
from app.core.llm import LLMAuthenticationError, LLMClient, LLMResponse, LLMUsage, Message
from app.core.metrics import record_agent_invocation
from app.core.retry_config import RetryConfig
from app.core.tracing import (
    SpanData,
    current_trace_context,
    get_default_span_recorder,
    new_span_id,
    now_utc_naive,
    prepare_payload,
    redact_sensitive,
    should_capture_payload,
    trace_scope,
)
from app.ports.credential import CredentialPort
from app.ports.llm import LLMPort
from app.ports.tracing import SpanRecorderPort
from app.utils.retry import async_retry
from app.utils.retry_guard import CostAwareRetryGuard

# --------------------------------------------------------------------------- 异常树


class AgentError(Exception):
    """Agent 异常基类；``retryable`` 供重试策略判定。"""

    retryable = False


class AgentInputError(AgentError):
    """输入不合法（不可重试）。"""


class AgentOutputError(AgentError):
    """输出不合法（不可重试）。"""


class AgentTimeoutError(AgentError):
    retryable = True


class AgentExecutionError(AgentError):
    retryable = True


class AgentDegradedError(AgentExecutionError):
    """服务因成本超限被停止（不可重试）。"""

    retryable = False


class CleaningError(AgentError):
    """清洗 Agent 业务异常。"""


class EvaluationError(AgentError):
    """评估 Agent 业务异常。"""


class ExtractionError(AgentError):
    """提取 Agent 业务异常。"""


class InsightError(AgentError):
    """洞察 Agent 业务异常。"""


class ReportError(AgentError):
    """报告 Agent 业务异常。"""


# --------------------------------------------------------------------------- 配置/结果


def load_prompt_version(prompt_dir: Path, *, default: str = "v1.0.0") -> str:
    """从 ``<prompt_dir>/version.txt`` 读取当前 Prompt 版本。

    该文件是多版本串联的 changelog，**首个 ``vX.Y.Z`` 行**即当前版本；
    缺失或不可读时回退 ``default``（不阻塞 Agent 执行）。
    """
    path = prompt_dir / "version.txt"
    if not path.is_file():
        return default
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(r"\s*(v\d+\.\d+\.\d+)", line)
            if match:
                return match.group(1)
    except OSError:
        return default
    return default


@dataclass
class AgentConfig:
    """Agent 配置（模型 id 不写死，默认取全局配置）。"""

    name: str
    version: str = "v1.0.0"
    model: str = field(default_factory=lambda: settings.DEFAULT_LLM_MODEL)
    temperature: float = field(default_factory=lambda: settings.DEFAULT_TEMPERATURE)
    max_tokens: int = field(default_factory=lambda: settings.DEFAULT_MAX_TOKENS)
    timeout: float = field(default_factory=lambda: float(settings.DEFAULT_TIMEOUT))
    max_retries: int = 3
    retry_base_delay: float = 1.0
    max_retry_tokens: int = 20_000


@dataclass
class AgentResult:
    """Agent 执行结果（唯一对外返回类型）。"""

    success: bool
    data: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    duration: float = 0.0
    token_usage: dict[str, int] = field(default_factory=lambda: {"input": 0, "output": 0})
    cost: Decimal = Decimal("0")
    # 失败结构类型（异常类名）；成功为 None。用于区分输出违约/执行失败。
    error_type: str | None = None
    # 最后一次实际用于解析的模型输出原文（含修复轮）；默认 None，不影响既有 Agent。
    raw_text: str | None = None
    # 首次（未修复）模型输出；仅结构化失败时保留，便于定位原始非法点。
    original_raw_text: str | None = None


# --------------------------------------------------------------------------- 基类

#: 进程级共享的 LLM 客户端（按 model + timeout 复用）。
#: 之前每个 agent 实例、每次 BYOK 调用都新建 httpx 连接池且从不关闭，
#: 长驻 worker 会持续泄漏文件描述符。
_LLM_CLIENTS: dict[tuple[str, float], LLMClient] = {}


def _shared_llm(model: str, timeout: float) -> LLMClient:
    """取共享客户端（服务端 Key 场景）；进程内复用，避免连接池泄漏。"""
    key = (model, float(timeout))
    client = _LLM_CLIENTS.get(key)
    if client is None:
        client = LLMClient(model=model, timeout=timeout)
        _LLM_CLIENTS[key] = client
    return client


class BaseAgent(ABC):
    """所有 Agent 的基类。"""

    #: 子类可声明输出 Schema；声明后 invoke 会走结构化输出兜底
    output_schema: type[BaseModel] | None = None

    def __init__(
        self,
        config: AgentConfig,
        *,
        llm: LLMPort | None = None,
        credentials: CredentialPort | None = None,
        span_recorder: SpanRecorderPort | None = None,
    ) -> None:
        self.config = config
        # BYOK 凭据通过端口注入（agents 不依赖 services）
        self.credentials = credentials
        # 链路追踪端口：未注入时在调用期按需回退到全局 Recorder
        self.span_recorder = span_recorder
        # 依赖端口而不是具体客户端：测试可注入 fake，换供应商只改实现
        self.llm: LLMPort = llm or _shared_llm(config.model, config.timeout)
        self.tools: dict[str, Any] = {}
        self._prompt: str | None = None
        self._init_tools()

    # -- 子类必须实现 -----------------------------------------------------
    @abstractmethod
    def _init_tools(self) -> None:
        """初始化工具（纯 Python 函数，不做 LLM tool-calling）。"""

    @abstractmethod
    def _load_prompt(self) -> str:
        """加载 system prompt（来自 ``app/prompts/`` 资产）。"""

    @abstractmethod
    def _create_agent(self, input_data: Mapping[str, Any]) -> Sequence[Message]:
        """组装本次调用的 messages（框架无关）。"""

    @abstractmethod
    def _validate_input(self, input_data: Mapping[str, Any]) -> None:
        """输入校验；不合法抛 ``AgentInputError``。"""

    @abstractmethod
    def _validate_output(self, data: Any) -> dict[str, Any]:
        """输出校验/归一化；不合法抛 ``AgentOutputError``。"""

    def _validate_parsed(self, model: Any) -> None:
        """业务校验钩子：schema 合法但内容不可用时抛 ``ValueError``。

        与 ``_validate_output`` 的区别：这里抛出的错误会**进入结构化修复轮**
        （``parse_with_repair`` 的 validator），而不是直接判失败。
        典型场景：模型选了 ``structure=summary`` 却返回空 summary。
        """
        return None

    def _repair_example(self) -> str | None:
        """结构化修复轮使用的完整合法 JSON 示例；默认不提供。"""
        return None

    # -- 对外唯一入口 -----------------------------------------------------
    async def invoke(
        self,
        input_data: Mapping[str, Any],
        *,
        session: AsyncSession | None = None,
        task_id: uuid.UUID | str | None = None,
        scope: str | None = None,
        user_id: uuid.UUID | None = None,
        datasource_id: uuid.UUID | None = None,
    ) -> AgentResult:
        """执行 Agent；任何异常都收敛为 ``AgentResult(success=False)``。

        ``scope`` 标识同一任务内的第几次业务调用（如 ``clean:<raw_id>``），
        用于成本表幂等键，避免同任务多次调用互相覆盖。
        """
        started = time.perf_counter()
        span_started_at = now_utc_naive()
        parent_ctx = current_trace_context()
        span_trace_id = parent_ctx.trace_id if parent_ctx is not None else uuid.uuid4()
        span_parent_id = parent_ctx.parent_span_id if parent_ctx is not None else None
        span_id = new_span_id()
        model = self.config.model
        level = DegradationLevel.NORMAL
        attempts = 0
        token_usage = {"input": 0, "output": 0}
        guard_hits: list[str] = []
        # 修复轮也会消耗 token，失败时要一起记账（否则失败调用显示 0 token）
        repair_usage: list[LLMUsage] = []
        # 结构化解析可能触发修复轮：记录「最终实际用于解析」的原始文本
        raw_text_sink: list[str] = []
        last_raw_text: str | None = None

        def _parse_uuid_val(raw: uuid.UUID | str | None) -> uuid.UUID | None:
            if isinstance(raw, uuid.UUID):
                return raw
            if isinstance(raw, str) and raw:
                try:
                    return uuid.UUID(raw)
                except ValueError:
                    return None
            return None

        resolved_task_id = _parse_uuid_val(task_id) or (
            parent_ctx.task_id if parent_ctx is not None else None
        )
        resolved_user_id = user_id or (parent_ctx.user_id if parent_ctx is not None else None)
        resolved_ds_id = datasource_id or (
            parent_ctx.datasource_id if parent_ctx is not None else None
        )
        resolved_rag_trace_id = parent_ctx.rag_trace_id if parent_ctx is not None else None

        async def _emit_span(
            *,
            span_status: str,
            duration_s: float,
            output_value: Any = None,
            cost_usd: Decimal = Decimal("0"),
            error: Exception | None = None,
        ) -> None:
            recorder = self.span_recorder or get_default_span_recorder()
            if recorder is None:
                return
            duration_ms = max(int(duration_s * 1000), 0)
            capture = should_capture_payload(
                span_kind="agent",
                agent_name=self.config.name,
                status=span_status,
                duration_ms=duration_ms,
            )
            in_payload, in_trunc = prepare_payload(input_data, capture=capture)
            out_payload, out_trunc = prepare_payload(output_value, capture=capture)
            attrs: dict[str, Any] = {
                "gen_ai.system": "openai_compatible",
                "gen_ai.operation.name": "chat",
                "gen_ai.request.model": model,
                "gen_ai.request.temperature": self.config.temperature,
                "gen_ai.usage.input_tokens": token_usage["input"],
                "gen_ai.usage.output_tokens": token_usage["output"],
                "agent.name": self.config.name,
                "agent.version": self.config.version,
                "agent.attempts": attempts + 1,
                "agent.degradation": level.value,
                "agent.key_source": key_source,
            }
            if scope:
                attrs["agent.scope"] = scope
            if resolved_rag_trace_id is not None:
                attrs["rag_trace_id"] = str(resolved_rag_trace_id)
            span = SpanData(
                trace_id=span_trace_id,
                span_id=span_id,
                parent_span_id=span_parent_id,
                task_id=resolved_task_id,
                rag_trace_id=resolved_rag_trace_id,
                user_id=resolved_user_id,
                datasource_id=resolved_ds_id,
                span_kind="agent",
                name=f"{self.config.name}.invoke",
                agent_name=self.config.name,
                model=model,
                status=span_status,
                started_at=span_started_at,
                ended_at=now_utc_naive(),
                duration_ms=duration_ms,
                input_tokens=token_usage["input"],
                output_tokens=token_usage["output"],
                cost_usd=cost_usd,
                attributes=attrs,
                input_payload=in_payload,
                output_payload=out_payload,
                payload_captured=capture,
                payload_truncated=in_trunc or out_trunc,
                error_type=type(error).__name__ if error is not None else None,
                error_message=redact_sensitive(str(error))[:2000] if error is not None else None,
            )
            try:
                await recorder.record_span(span)
            except Exception as rec_exc:  # noqa: BLE001 - 链路记录失败不得影响 Agent 返回
                logger.warning("agent span emit failed agent={} err={}", self.config.name, rec_exc)

        # ── BYOK：解析本次调用使用的凭据（必须在 try 之外，异常向上冒泡） ──
        # 只有"有 user_id + session"且未开 fallback 时才要求用户 Key；
        # session 为 None 的 POC/单测路径保持现状（走 self.llm）。
        byok_key: str | None = None
        cred_base_url: str | None = None
        cred_model: str | None = None
        agent_llm = self.llm
        if not settings.ALLOW_SERVER_KEY_FALLBACK and user_id is not None and session is not None:
            if self.credentials is None:
                # 未注入凭据端口 → 无法解析用户 Key，按「未配置」处理（fail closed）
                raise LLMCredentialNotConfiguredError()
            credential = await self.credentials.resolve_api_key(session, user_id)
            if credential is None:
                raise LLMCredentialNotConfiguredError()
            if credential.status != "active":
                raise LLMCredentialInvalidError()
            byok_key = credential.api_key
            cred_base_url = getattr(credential, "base_url", None)
            cred_model = getattr(credential, "model", None)
            agent_llm = LLMClient(
                model=cred_model or self.config.model,
                base_url=cred_base_url,
                timeout=self.config.timeout,
                api_key=byok_key,
            )
        # ── END BYOK ──
        key_source = "user" if byok_key is not None else "server"

        try:
            # 输入来自用户数据（不可信）：先中和显式 Prompt 注入，再校验/组装 messages
            sanitized_input, guard_hits = neutralize_payload(input_data)
            if guard_hits:
                logger.warning(
                    "prompt injection suspected agent={} hits={}",
                    self.config.name,
                    guard_hits[:5],
                )
            self._validate_input(sanitized_input)

            level = await self._resolve_level(session, user_id)
            if DegradationManager.is_service_stopped(level):
                raise AgentDegradedError("AI service stopped: daily cost limit reached")
            if cred_base_url or cred_model:
                model = (
                    cred_model or self.config.model or ""
                ).strip() or settings.DEFAULT_LLM_MODEL
            else:
                model = DegradationManager.model_for_level(level, preferred_model=self.config.model)

            messages = list(self._create_agent(sanitized_input))
            retry_config = RetryConfig(
                max_retries=self.config.max_retries,
                initial_delay=self.config.retry_base_delay,
                timeout=self.config.timeout,
                max_retry_tokens=self.config.max_retry_tokens,
            )
            guard = CostAwareRetryGuard(self.config.max_retry_tokens)

            async def _call(attempt: int) -> LLMResponse:
                nonlocal attempts
                attempts = attempt
                response = await agent_llm.chat(
                    messages,
                    model=model,
                    temperature=self.config.temperature,
                    max_tokens=self.config.max_tokens,
                )
                token_usage["input"] += response.usage.input_tokens
                token_usage["output"] += response.usage.output_tokens
                return response

            with trace_scope(
                trace_id=span_trace_id,
                span_id=span_id,
                task_id=resolved_task_id,
                rag_trace_id=resolved_rag_trace_id,
                user_id=resolved_user_id,
                datasource_id=resolved_ds_id,
            ):
                response = await async_retry(_call, config=retry_config, guard=guard)
                last_raw_text = response.content

                payload: Any = response.content
                if self.output_schema is not None:
                    payload = await self._parse_structured_output(
                        self.output_schema,
                        text=response.content,
                        llm=agent_llm,
                        usage_collector=repair_usage,
                        validator=self._validate_parsed,
                        raw_sink=raw_text_sink,
                        repair_example=self._repair_example(),
                        model_name=model,
                        retry_config=retry_config,
                    )
                data = self._validate_output(payload)

            for usage in repair_usage:
                token_usage["input"] += usage.input_tokens
                token_usage["output"] += usage.output_tokens
            duration = time.perf_counter() - started
            usage_total = LLMUsage(
                input_tokens=token_usage["input"],
                output_tokens=token_usage["output"],
            )
            cost = compute_cost(usage_total).total_cost
            result = AgentResult(
                success=True,
                data=data,
                metadata={
                    "agent": self.config.name,
                    "version": self.config.version,
                    "model": model,
                    "degradation": level.value,
                    "attempts": attempts + 1,
                    "input_guard_hits": len(guard_hits),
                },
                warnings=list(guard_hits),
                duration=duration,
                token_usage=token_usage,
                cost=cost,
                raw_text=raw_text_sink[-1] if raw_text_sink else last_raw_text,
            )
            await self._track_success(
                session,
                usage=usage_total,
                model=model,
                task_id=task_id,
                attempt=attempts,
                scope=scope,
                user_id=user_id,
                datasource_id=datasource_id,
                duration=duration,
                key_source=key_source,
            )
            record_agent_invocation(
                agent=self.config.name, status="success", duration_seconds=duration
            )
            await _emit_span(
                span_status="ok",
                duration_s=duration,
                output_value=data,
                cost_usd=cost,
            )
            return result

        except Exception as exc:  # noqa: BLE001 - 对外统一返回失败结果
            duration = time.perf_counter() - started
            logger.opt(exception=exc).warning(
                "agent execution failed agent={} error={}",
                self.config.name,
                type(exc).__name__,
            )
            await self._track_failure(
                session,
                error=exc,
                model=model,
                task_id=task_id,
                attempt=attempts,
                scope=scope,
                user_id=user_id,
                datasource_id=datasource_id,
                duration=duration,
                key_source=key_source,
                usage=LLMUsage(
                    input_tokens=token_usage["input"]
                    + sum(item.input_tokens for item in repair_usage),
                    output_tokens=token_usage["output"]
                    + sum(item.output_tokens for item in repair_usage),
                ),
            )

            await _emit_span(
                span_status="error",
                duration_s=duration,
                output_value=getattr(exc, "raw_output", None) or last_raw_text,
                cost_usd=compute_cost(
                    LLMUsage(
                        input_tokens=token_usage["input"],
                        output_tokens=token_usage["output"],
                    )
                ).total_cost,
                error=exc,
            )

            # ── BYOK：用户 Key 失效 → 幂等标记 invalid，抛可读错误（不回退服务端 Key） ──
            if (
                isinstance(exc, LLMAuthenticationError)
                and byok_key is not None
                and user_id is not None
                and self.credentials is not None
            ):
                await self.credentials.mark_invalid(user_id)
                record_agent_invocation(
                    agent=self.config.name, status="failed", duration_seconds=duration
                )
                raise LLMCredentialInvalidError() from exc

            record_agent_invocation(
                agent=self.config.name, status="failed", duration_seconds=duration
            )
            return AgentResult(
                success=False,
                metadata={
                    "agent": self.config.name,
                    "version": self.config.version,
                    "model": model,
                    "degradation": level.value,
                    "attempts": attempts + 1,
                    "input_guard_hits": len(guard_hits),
                },
                errors=[f"{type(exc).__name__}: {exc}"],
                error_type=type(exc).__name__,
                warnings=list(guard_hits),
                duration=duration,
                token_usage=token_usage,
                raw_text=getattr(exc, "raw_output", None) or last_raw_text,
                original_raw_text=getattr(exc, "original_output", None),
            )

        finally:
            # BYOK 是每次调用临时新建的客户端，必须关闭，否则连接池随调用累积
            if byok_key is not None and agent_llm is not self.llm:
                await agent_llm.aclose()

    # -- 内部辅助 ---------------------------------------------------------
    async def _resolve_level(
        self, session: AsyncSession | None, user_id: uuid.UUID | None
    ) -> DegradationLevel:
        return await DegradationManager(session).get_level(user_id=user_id)

    async def _track_success(
        self,
        session: AsyncSession | None,
        *,
        usage: LLMUsage,
        model: str,
        task_id: uuid.UUID | str | None,
        attempt: int,
        scope: str | None = None,
        user_id: uuid.UUID | None,
        datasource_id: uuid.UUID | None,
        duration: float,
        key_source: str = "server",
    ) -> None:
        if session is None or not settings.LLM_CALL_LOG_ENABLED:
            return
        synthetic = LLMResponse(
            content="",
            usage=usage,
            model=model,
            latency_ms=duration * 1000,
        )
        try:
            await CostTracker(session).track(
                response=synthetic,
                task_id=task_id,
                attempt=attempt,
                scope=scope,
                user_id=user_id,
                datasource_id=datasource_id,
                agent_name=self.config.name,
                agent_version=self.config.version,
                key_source=key_source,
            )
        except Exception as exc:  # noqa: BLE001 - 追踪失败不应影响业务结果
            logger.opt(exception=exc).error("cost tracking failed")

    async def _track_failure(
        self,
        session: AsyncSession | None,
        *,
        error: BaseException,
        model: str,
        task_id: uuid.UUID | str | None,
        attempt: int,
        scope: str | None = None,
        user_id: uuid.UUID | None,
        datasource_id: uuid.UUID | None,
        duration: float,
        key_source: str = "server",
        usage: LLMUsage | None = None,
    ) -> None:
        if session is None or not settings.LLM_CALL_LOG_ENABLED:
            return
        try:
            await CostTracker(session).record_failure(
                error=error,
                model=model,
                task_id=task_id,
                attempt=attempt,
                scope=scope,
                user_id=user_id,
                datasource_id=datasource_id,
                agent_name=self.config.name,
                agent_version=self.config.version,
                duration_seconds=duration,
                key_source=key_source,
                usage=usage,
            )
        except Exception as exc:  # noqa: BLE001
            logger.opt(exception=exc).error("failure tracking failed")

    async def _parse_structured_output(
        self,
        schema: type[BaseModel],
        *,
        text: str,
        llm: Any,
        usage_collector: list[LLMUsage] | None = None,
        validator: Any = None,
        raw_sink: list[str] | None = None,
        repair_example: str | None = None,
        model_name: str | None = None,
        retry_config: Any | None = None,
    ) -> Any:
        """Parse structured output; overridable for version-gated repair strategies."""
        return await _parse_structured(
            schema,
            text=text,
            llm=llm,
            usage_collector=usage_collector if usage_collector is not None else [],
            validator=validator,
            raw_sink=raw_sink,
            repair_example=repair_example,
            model_name=model_name,
            retry_config=retry_config,
        )


async def _parse_structured(
    schema: type[BaseModel],
    *,
    text: str,
    llm: LLMPort,
    usage_collector: list[LLMUsage],
    validator: Callable[[Any], None] | None = None,
    raw_sink: list[str] | None = None,
    repair_example: str | None = None,
    model_name: str | None = None,
    retry_config: Any | None = None,
) -> BaseModel:
    """延迟导入避免模块循环（structured_output 依赖 llm，不依赖 base）。"""
    from app.agents.structured_output import parse_with_repair

    return await parse_with_repair(
        text=text,
        schema=schema,
        llm=llm,
        usage_collector=usage_collector,
        validator=validator,
        raw_sink=raw_sink,
        repair_example=repair_example,
        model_name=model_name,
        retry_config=retry_config,
    )


__all__ = [
    "AgentConfig",
    "AgentDegradedError",
    "AgentError",
    "AgentExecutionError",
    "AgentInputError",
    "AgentOutputError",
    "AgentResult",
    "AgentTimeoutError",
    "BaseAgent",
    "CleaningError",
    "EvaluationError",
    "ExtractionError",
    "InsightError",
    "ReportError",
    "load_prompt_version",
]
