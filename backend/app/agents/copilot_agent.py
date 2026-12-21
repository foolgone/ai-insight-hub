"""平台可配置交互式 Copilot Agent（方案 A：全自研有界 ReAct 循环）。

设计约束（对齐 AGENTS.md）：
- 严禁依赖 ``app/services`` 或 ``app/repositories``，所有数据查询通过 ``CopilotToolPort`` 注入；
- 复用 BYOK 凭据解析（含第三方 OpenAI 兼容端点与模型）、提示词防注入中和、成本计算与
  Phase 3A ``SpanData`` 链路追踪；
- 若第三方模型不支持原生 ``tools`` 协议（首轮返回 400 ``LLMValidationError``），自动退化为
  「确定性预聚合上下文快照 + 流式解读」，确保任意已配置模型可用。
"""
from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from decimal import Decimal
from typing import Any

from loguru import logger

from app.agents.guards import neutralize_payload
from app.core.config import settings
from app.core.cost_tracker import compute_cost
from app.core.exceptions import LLMCredentialInvalidError, LLMCredentialNotConfiguredError
from app.core.llm import (
    LLMAuthenticationError,
    LLMClient,
    LLMError,
    LLMResponse,
    LLMUsage,
    LLMValidationError,
)
from app.core.tracing import (
    SpanData,
    current_trace_context,
    get_default_span_recorder,
    new_span_id,
    now_utc_naive,
    prepare_payload,
    redact_sensitive,
    should_capture_payload,
)
from app.ports.copilot import CopilotToolPort, CopilotToolResult, CopilotToolSpec
from app.ports.credential import CredentialPort

_MAX_TOOL_RESULT_CHARS = 12_000
_STREAM_CHUNK_CHARS = 48


def _parse_arguments(raw: str) -> dict[str, Any]:
    if not raw or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except ValueError:
        return {}


def _iter_text_chunks(text: str, size: int = _STREAM_CHUNK_CHARS) -> list[str]:
    if not text:
        return []
    return [text[i : i + size] for i in range(0, len(text), size)]


def _merge_action_cards(
    existing: list[dict[str, Any]],
    incoming: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    seen = {str(c.get("action_id") or "") for c in existing if c.get("action_id")}
    added: list[dict[str, Any]] = []
    for item in incoming:
        aid = str(item.get("action_id") or "")
        if not aid or aid in seen:
            continue
        seen.add(aid)
        card = dict(item)
        existing.append(card)
        added.append(card)
    return added


def _merge_citations(
    existing: list[dict[str, Any]],
    incoming: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    seen = {(c.get("kind"), c.get("id")) for c in existing}
    for item in incoming:
        key = (item.get("kind"), item.get("id"))
        if key in seen or not item.get("id"):
            continue
        seen.add(key)
        existing.append(dict(item))
    return existing


class CopilotAgent:
    """有界多轮工具调用 Agent（输出标准化 SSE 事件字典流）。"""

    def __init__(
        self,
        *,
        tool_port: CopilotToolPort,
        credentials: CredentialPort | None = None,
        llm: LLMClient | None = None,
        timeout: float = 90.0,
    ) -> None:
        self._tools = tool_port
        self._credentials = credentials
        self._llm = llm
        self._timeout = timeout

    async def _resolve_client(
        self,
        *,
        session: Any,
        user_id: uuid.UUID | None,
    ) -> tuple[LLMClient, bool, str | None, str]:
        """解析本次会话使用的 LLMClient；返回 (client, should_close, effective_model, key_source)。"""
        if not settings.ALLOW_SERVER_KEY_FALLBACK and user_id is not None and session is not None:
            if self._credentials is None:
                raise LLMCredentialNotConfiguredError()
            cred = await self._credentials.resolve_api_key(session, user_id)
            if cred is None:
                raise LLMCredentialNotConfiguredError()
            if cred.status != "active":
                raise LLMCredentialInvalidError()
            cred_model = getattr(cred, "model", None)
            cred_base_url = getattr(cred, "base_url", None)
            client = LLMClient(
                model=cred_model,
                base_url=cred_base_url,
                api_key=cred.api_key,
                timeout=self._timeout,
            )
            return client, True, cred_model or settings.DEFAULT_LLM_MODEL, "user"

        if self._llm is not None:
            return self._llm, False, self._llm.model, "server"

        client = LLMClient(timeout=self._timeout)
        return client, True, client.model, "server"

    async def _emit_span(
        self,
        *,
        trace_id: uuid.UUID,
        span_id: str,
        parent_span_id: str | None,
        span_kind: str,
        name: str,
        started_at: Any,
        duration_ms: int,
        status: str,
        user_id: uuid.UUID | None,
        model: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: Decimal = Decimal("0"),
        attributes: dict[str, Any] | None = None,
        input_obj: Any = None,
        output_obj: Any = None,
        error: BaseException | None = None,
    ) -> None:
        recorder = get_default_span_recorder()
        if recorder is None:
            return
        capture = should_capture_payload(
            span_kind=span_kind,
            agent_name="copilot_agent",
            status=status,
            duration_ms=duration_ms,
        )
        in_payload, in_trunc = prepare_payload(input_obj, capture=capture)
        out_payload, out_trunc = prepare_payload(output_obj, capture=capture)
        span = SpanData(
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id=parent_span_id,
            user_id=user_id,
            span_kind=span_kind,
            name=name,
            agent_name="copilot_agent",
            model=model,
            status=status,
            started_at=started_at,
            ended_at=now_utc_naive(),
            duration_ms=duration_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            attributes=attributes or {},
            input_payload=in_payload,
            output_payload=out_payload,
            payload_captured=capture,
            payload_truncated=in_trunc or out_trunc,
            error_type=type(error).__name__ if error is not None else None,
            error_message=redact_sensitive(str(error))[:2000] if error is not None else None,
        )
        try:
            await recorder.record_span(span)
        except Exception as exc:  # noqa: BLE001 - Span 写入失败不影响主流程
            logger.warning("copilot span emit failed err={}", exc)

    async def stream_turn(
        self,
        *,
        session: Any,
        user_id: uuid.UUID | None,
        module_key: str,
        system_prompt: str,
        history: Sequence[Mapping[str, str]],
        user_message: str,
        custom_instructions: str = "",
        max_steps: int = 6,
    ) -> AsyncIterator[dict[str, Any]]:
        """执行一轮有界 ReAct 对话并流式产出 SSE 事件。"""
        client, should_close, effective_model, key_source = await self._resolve_client(
            session=session, user_id=user_id
        )
        ctx = current_trace_context()
        trace_id = ctx.trace_id if ctx else uuid.uuid4()
        root_span_id = new_span_id()
        root_started = now_utc_naive()
        t0 = time.perf_counter()

        sanitized_user, _guard_hits = neutralize_payload({"message": user_message})
        clean_user_msg = str(sanitized_user.get("message") or user_message)

        sys_parts = [system_prompt]
        if custom_instructions.strip():
            sys_parts.append(f"## 用户补充业务指令\n{custom_instructions.strip()}")
        messages: list[dict[str, Any]] = [{"role": "system", "content": "\n\n".join(sys_parts)}]
        for item in history[-8:]:
            role = item.get("role")
            content = (item.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content[:3000]})
        messages.append({"role": "user", "content": clean_user_msg})

        specs: tuple[CopilotToolSpec, ...] = self._tools.list_tools()
        spec_by_name = {s.name: s for s in specs}
        openai_tools = [s.to_openai_tool() for s in specs]

        tool_traces: list[dict[str, Any]] = []
        citations: list[dict[str, Any]] = []
        action_cards: list[dict[str, Any]] = []
        usage_totals = {"input": 0, "output": 0}
        used_model = effective_model or client.model
        final_answer = ""
        turn_status = "ok"
        turn_error: BaseException | None = None
        need_separator_before_next_text = False

        try:
            for step in range(max(1, max_steps)):
                step_streamed_text = False
                resp: LLMResponse | None = None
                try:
                    if hasattr(client, "stream_chat"):
                        async for ev in client.stream_chat(
                            messages,
                            model=effective_model,
                            temperature=0.2,
                            tools=openai_tools or None,
                        ):
                            if ev.kind == "delta" and ev.text:
                                if need_separator_before_next_text:
                                    yield {"event": "token", "data": {"text": "\n\n"}}
                                    need_separator_before_next_text = False
                                step_streamed_text = True
                                yield {"event": "token", "data": {"text": ev.text}}
                            elif ev.kind == "done" and ev.response is not None:
                                resp = ev.response
                        if resp is None:
                            resp = LLMResponse(
                                content="",
                                usage=LLMUsage(),
                                model=used_model,
                                latency_ms=0.0,
                            )
                    else:
                        resp = await client.chat(
                            messages,
                            model=effective_model,
                            temperature=0.2,
                            tools=openai_tools or None,
                        )
                except LLMValidationError as exc:
                    # 第三方小模型不支持原生 tools 时，自动退化为预聚合摘要 + 流式解读
                    if step == 0 and openai_tools:
                        logger.info("copilot tool-calling fallback triggered: {}", exc)
                        t_fb = time.perf_counter()
                        fb_started = now_utc_naive()
                        snapshot = await self._tools.build_fallback_context()
                        fb_ms = int((time.perf_counter() - t_fb) * 1000)
                        fb_trace = {
                            "name": "preload_snapshot",
                            "label": "预拉取模块数据摘要",
                            "status": "ok",
                            "summary": "当前模型不支持原生工具调用，已自动预加载模块核心摘要",
                            "duration_ms": fb_ms,
                        }
                        tool_traces.append(fb_trace)
                        yield {
                            "event": "tool_start",
                            "data": {"name": fb_trace["name"], "label": fb_trace["label"]},
                        }
                        yield {"event": "tool_result", "data": fb_trace}
                        snapshot_json = json.dumps(snapshot, ensure_ascii=False)[
                            :_MAX_TOOL_RESULT_CHARS
                        ]
                        fb_messages = list(messages)
                        fb_messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "以下是系统预采集的真实数据摘要，请严格依据这些真实数据回答上一条问题"
                                    "（严禁编造摘要外数字）：\n"
                                    f"{snapshot_json}"
                                ),
                            }
                        )
                        chunks: list[str] = []
                        if hasattr(client, "stream_chat"):
                            async for ev in client.stream_chat(
                                fb_messages, model=effective_model, temperature=0.2, tools=None
                            ):
                                if ev.kind == "delta" and ev.text:
                                    chunks.append(ev.text)
                                    yield {"event": "token", "data": {"text": ev.text}}
                                elif ev.kind == "done" and ev.response is not None:
                                    usage_totals["input"] += ev.response.usage.input_tokens
                                    usage_totals["output"] += ev.response.usage.output_tokens
                                    used_model = ev.response.model or used_model
                        else:
                            async for delta in client.stream(
                                fb_messages, model=effective_model, temperature=0.2
                            ):
                                chunks.append(delta)
                                yield {"event": "token", "data": {"text": delta}}
                        final_answer = "".join(chunks)
                        await self._emit_span(
                            trace_id=trace_id,
                            span_id=new_span_id(),
                            parent_span_id=root_span_id,
                            span_kind="tool",
                            name="copilot.preload_snapshot",
                            started_at=fb_started,
                            duration_ms=fb_ms,
                            status="ok",
                            user_id=user_id,
                            output_obj=snapshot,
                        )
                        break
                    raise

                usage_totals["input"] += resp.usage.input_tokens
                usage_totals["output"] += resp.usage.output_tokens
                used_model = resp.model or used_model

                if not resp.tool_calls:
                    final_answer = resp.content or ""
                    if not step_streamed_text:
                        for piece in _iter_text_chunks(final_answer):
                            yield {"event": "token", "data": {"text": piece}}
                    break

                if step_streamed_text:
                    need_separator_before_next_text = True

                # 记录 assistant 工具调用消息，并逐个执行只读工具
                messages.append(
                    {
                        "role": "assistant",
                        "content": resp.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id or f"call_{step}_{idx}",
                                "type": "function",
                                "function": {"name": tc.name, "arguments": tc.arguments},
                            }
                            for idx, tc in enumerate(resp.tool_calls)
                        ],
                    }
                )

                for idx, tc in enumerate(resp.tool_calls):
                    call_id = tc.id or f"call_{step}_{idx}"
                    spec = spec_by_name.get(tc.name)
                    label = spec.label if spec else tc.name
                    yield {"event": "tool_start", "data": {"name": tc.name, "label": label}}

                    tool_started = now_utc_naive()
                    t_tool = time.perf_counter()
                    parsed_args = _parse_arguments(tc.arguments)
                    try:
                        res: CopilotToolResult = await self._tools.execute(tc.name, parsed_args)
                    except Exception as tool_exc:  # noqa: BLE001
                        logger.warning("copilot tool failed name={} err={}", tc.name, tool_exc)
                        res = CopilotToolResult(
                            summary=f"工具执行失败：{tool_exc}",
                            data={"error": str(tool_exc)},
                            is_error=True,
                        )
                    tool_ms = int((time.perf_counter() - t_tool) * 1000)
                    trace_entry: dict[str, Any] = {
                        "name": tc.name,
                        "label": label,
                        "status": "error" if res.is_error else "ok",
                        "summary": res.summary,
                        "duration_ms": tool_ms,
                    }
                    if res.probe_report is not None:
                        trace_entry["probe_report"] = res.probe_report
                    if res.export_artifact is not None:
                        trace_entry["export_artifact"] = res.export_artifact
                    tool_traces.append(trace_entry)
                    _merge_citations(citations, res.citations)
                    added_cards = _merge_action_cards(action_cards, res.action_cards)
                    yield {"event": "tool_result", "data": trace_entry}
                    for card in added_cards:
                        yield {"event": "action_card", "data": card}

                    await self._emit_span(
                        trace_id=trace_id,
                        span_id=new_span_id(),
                        parent_span_id=root_span_id,
                        span_kind="tool",
                        name=f"copilot.{tc.name}",
                        started_at=tool_started,
                        duration_ms=tool_ms,
                        status="error" if res.is_error else "ok",
                        user_id=user_id,
                        attributes={"copilot.module": module_key, "copilot.tool": tc.name},
                        input_obj=parsed_args,
                        output_obj=res.data,
                    )

                    tool_payload = json.dumps(res.data, ensure_ascii=False, default=str)
                    if len(tool_payload) > _MAX_TOOL_RESULT_CHARS:
                        tool_payload = tool_payload[:_MAX_TOOL_RESULT_CHARS] + "...[TRUNCATED]"
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "content": tool_payload,
                        }
                    )
            else:
                # 达到最大步数预算：收敛为最终文本输出（不再传 tools）
                limit_prompt = (
                    "已达到本轮工具调用步数上限，请立即基于目前已获取的数据与已生成的确认卡片给出结构化结论，禁止继续请求工具。"
                    if action_cards
                    else (
                        "已达到本轮工具调用步数上限，请立即基于目前已获取的数据给出结构化结论，禁止继续请求工具。"
                        "注意：本轮尚未调用或未成功生成任何确认动作卡片，严禁声称「已生成确认卡片」或让用户「点击确认执行」；"
                        "如需发起写操作，请明确告知用户本轮查询已达步数上限，请直接回复「确认生成卡片」即可立即生成。"
                    )
                )
                messages.append({"role": "user", "content": limit_prompt})
                chunks = []
                if hasattr(client, "stream_chat"):
                    async for ev in client.stream_chat(
                        messages, model=effective_model, temperature=0.2, tools=None
                    ):
                        if ev.kind == "delta" and ev.text:
                            if need_separator_before_next_text:
                                yield {"event": "token", "data": {"text": "\n\n"}}
                                need_separator_before_next_text = False
                            chunks.append(ev.text)
                            yield {"event": "token", "data": {"text": ev.text}}
                        elif ev.kind == "done" and ev.response is not None:
                            usage_totals["input"] += ev.response.usage.input_tokens
                            usage_totals["output"] += ev.response.usage.output_tokens
                            used_model = ev.response.model or used_model
                else:
                    async for delta in client.stream(
                        messages, model=effective_model, temperature=0.2
                    ):
                        chunks.append(delta)
                        yield {"event": "token", "data": {"text": delta}}
                final_answer = "".join(chunks)

            if citations:
                yield {"event": "citations", "data": {"citations": citations}}

            token_usage = {
                "input": usage_totals["input"],
                "output": usage_totals["output"],
                "total": usage_totals["input"] + usage_totals["output"],
            }
            yield {
                "event": "done",
                "data": {
                    "content": final_answer,
                    "tool_calls": tool_traces,
                    "citations": citations,
                    "action_cards": action_cards,
                    "token_usage": token_usage,
                    "model": used_model,
                },
            }
        except LLMAuthenticationError as exc:
            turn_status = "error"
            turn_error = exc
            if key_source == "user" and user_id is not None and self._credentials is not None:
                await self._credentials.mark_invalid(user_id)
            yield {
                "event": "error",
                "data": {"code": "LLM_CREDENTIAL_INVALID", "message": "模型 API Key 无效或已失效，请更新配置"},
            }
        except LLMError as exc:
            turn_status = "error"
            turn_error = exc
            yield {"event": "error", "data": {"code": "LLM_ERROR", "message": str(exc)}}
        except Exception as exc:  # noqa: BLE001
            turn_status = "error"
            turn_error = exc
            logger.opt(exception=exc).error("copilot stream_turn unexpected failure")
            yield {"event": "error", "data": {"code": "INTERNAL_ERROR", "message": "助手执行异常，请稍后重试"}}
        finally:
            if should_close:
                await client.aclose()
            duration_ms = int((time.perf_counter() - t0) * 1000)
            usage_obj = LLMUsage(
                input_tokens=usage_totals["input"], output_tokens=usage_totals["output"]
            )
            await self._emit_span(
                trace_id=trace_id,
                span_id=root_span_id,
                parent_span_id=ctx.parent_span_id if ctx else None,
                span_kind="agent",
                name=f"copilot.{module_key}.turn",
                started_at=root_started,
                duration_ms=duration_ms,
                status=turn_status,
                user_id=user_id,
                model=used_model,
                input_tokens=usage_totals["input"],
                output_tokens=usage_totals["output"],
                cost_usd=compute_cost(usage_obj).total_cost,
                attributes={
                    "copilot.module": module_key,
                    "copilot.key_source": key_source,
                    "copilot.tool_count": len(tool_traces),
                    "copilot.action_card_count": len(action_cards),
                },
                input_obj={"message": clean_user_msg},
                output_obj={"content": final_answer[:1000], "citations": len(citations)},
                error=turn_error,
            )


__all__ = ["CopilotAgent"]
