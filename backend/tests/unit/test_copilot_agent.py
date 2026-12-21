"""Phase 5A CopilotAgent 单元测试（有界 ReAct 循环、弱模型降级、Span 链路与 BYOK）。"""
from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.agents.copilot_agent import CopilotAgent
from app.core import tracing as core_tracing
from app.core.exceptions import LLMCredentialNotConfiguredError
from app.core.llm import LLMResponse, LLMToolCall, LLMUsage, LLMValidationError
from app.ports.copilot import CopilotToolPort, CopilotToolResult, CopilotToolSpec
from app.ports.credential import ApiCredential

pytestmark = pytest.mark.unit


class _FakeTools(CopilotToolPort):
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fallback_called = False

    def list_tools(self) -> tuple[CopilotToolSpec, ...]:
        return (
            CopilotToolSpec(
                name="get_run_summary",
                label="获取评测汇总",
                description="读取汇总",
                parameters={"type": "object", "properties": {}},
            ),
        )

    async def execute(self, name: str, arguments: dict[str, Any]) -> CopilotToolResult:
        self.calls.append((name, arguments))
        return CopilotToolResult(
            summary="共 10 题",
            data={"total": 10},
            citations=({"kind": "rag_case", "id": "item-1", "label": "Q001 · C=0.20", "meta": {}},),
        )

    async def build_fallback_context(self) -> dict[str, Any]:
        self.fallback_called = True
        return {"total": 10, "mode": "fallback"}


class _FakeLLM:
    def __init__(self, responses: list[Any], stream_chunks: list[str] | None = None) -> None:
        self.model = "fake-model"
        self._responses = list(responses)
        self._stream_chunks = list(stream_chunks or ["降级", "结论"])
        self.chat_calls: list[dict[str, Any]] = []

    async def chat(
        self, messages, *, model=None, temperature=None, tools=None, **_kwargs
    ):  # noqa: ANN001, ANN202
        self.chat_calls.append({"messages": list(messages), "tools": tools, "model": model})
        nxt = self._responses.pop(0)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt

    async def stream(self, messages, *, model=None, temperature=None):  # noqa: ANN001, ANN202
        for ch in self._stream_chunks:
            yield ch

    async def aclose(self) -> None:
        return None


class _SpanRecorder:
    def __init__(self) -> None:
        self.spans: list[Any] = []

    async def record_span(self, span: Any) -> None:
        self.spans.append(span)

    async def flush(self) -> None:
        return None


async def test_copilot_agent_react_loop_and_spans(monkeypatch) -> None:
    recorder = _SpanRecorder()
    monkeypatch.setattr(core_tracing, "_DEFAULT_RECORDER", recorder)

    tools = _FakeTools()
    llm = _FakeLLM(
        [
            LLMResponse(
                content="",
                usage=LLMUsage(10, 5),
                model="deepseek-chat",
                latency_ms=10,
                tool_calls=(LLMToolCall(id="c1", name="get_run_summary", arguments="{}"),),
            ),
            LLMResponse(
                content="建议优先补充退货口径。",
                usage=LLMUsage(20, 10),
                model="deepseek-chat",
                latency_ms=12,
                tool_calls=(),
            ),
        ]
    )
    agent = CopilotAgent(tool_port=tools, llm=llm)  # type: ignore[arg-type]

    events: list[dict[str, Any]] = []
    async for ev in agent.stream_turn(
        session=None,
        user_id=uuid.uuid4(),
        module_key="rag_evaluation",
        system_prompt="系统提示",
        history=[],
        user_message="给我优化方案",
        custom_instructions="关注退货问题",
        max_steps=4,
    ):
        events.append(ev)

    names = [e["event"] for e in events]
    assert "tool_start" in names
    assert "tool_result" in names
    assert "token" in names
    assert "citations" in names
    assert names[-1] == "done"

    done_data = events[-1]["data"]
    assert done_data["content"] == "建议优先补充退货口径。"
    assert done_data["token_usage"] == {"input": 30, "output": 15, "total": 45}
    assert len(done_data["citations"]) == 1
    assert tools.calls == [("get_run_summary", {})]
    assert any(
        "关注退货问题" in m["content"] for m in llm.chat_calls[0]["messages"] if m["role"] == "system"
    )
    assert len(recorder.spans) == 2
    assert {s.span_kind for s in recorder.spans} == {"tool", "agent"}


async def test_copilot_agent_falls_back_when_tools_unsupported() -> None:
    tools = _FakeTools()
    llm = _FakeLLM(
        [LLMValidationError("tools is not supported", status_code=400)], stream_chunks=["离线", "汇总"]
    )
    agent = CopilotAgent(tool_port=tools, llm=llm)  # type: ignore[arg-type]

    events: list[dict[str, Any]] = []
    async for ev in agent.stream_turn(
        session=None,
        user_id=None,
        module_key="cleaning",
        system_prompt="清洗助手",
        history=[],
        user_message="总结质量",
    ):
        events.append(ev)

    assert tools.fallback_called is True
    assert events[-1]["event"] == "done"
    assert events[-1]["data"]["content"] == "离线汇总"


async def test_copilot_agent_max_steps_forces_final_synthesis() -> None:
    tools = _FakeTools()
    loop_resp = LLMResponse(
        content="",
        usage=LLMUsage(5, 5),
        model="m",
        latency_ms=5,
        tool_calls=(LLMToolCall(id="c1", name="get_run_summary", arguments="{}"),),
    )
    llm = _FakeLLM([loop_resp, loop_resp], stream_chunks=["收敛", "建议"])
    agent = CopilotAgent(tool_port=tools, llm=llm)  # type: ignore[arg-type]

    events = [
        ev
        async for ev in agent.stream_turn(
            session=None,
            user_id=None,
            module_key="rag_evaluation",
            system_prompt="评测助手",
            history=[],
            user_message="怎么改",
            max_steps=2,
        )
    ]
    assert len(tools.calls) == 2
    assert events[-1]["event"] == "done"
    assert events[-1]["data"]["content"] == "收敛建议"


async def test_copilot_agent_requires_byok_when_fallback_disabled(monkeypatch) -> None:
    from app.agents import copilot_agent as mod

    monkeypatch.setattr(mod.settings, "ALLOW_SERVER_KEY_FALLBACK", False)

    class _EmptyCreds:
        async def resolve_api_key(self, session, user_id):  # noqa: ANN001, ANN202
            return None

        async def mark_invalid(self, user_id):  # noqa: ANN001, ANN202
            return False

    agent = CopilotAgent(tool_port=_FakeTools(), credentials=_EmptyCreds())
    with pytest.raises(LLMCredentialNotConfiguredError):
        async for _ in agent.stream_turn(
            session=object(),
            user_id=uuid.uuid4(),
            module_key="rag_evaluation",
            system_prompt="sys",
            history=[],
            user_message="hi",
        ):
            pass


async def test_copilot_agent_passes_third_party_base_url_and_model(monkeypatch) -> None:
    from app.agents import copilot_agent as mod

    monkeypatch.setattr(mod.settings, "ALLOW_SERVER_KEY_FALLBACK", False)
    captured: list[dict[str, Any]] = []

    class _CapturingLLM(_FakeLLM):
        def __init__(self, **kwargs: Any) -> None:
            captured.append(kwargs)
            super().__init__(
                [
                    LLMResponse(
                        content="ok",
                        usage=LLMUsage(1, 1),
                        model=kwargs.get("model") or "m",
                        latency_ms=1,
                    )
                ]
            )

    class _Creds:
        async def resolve_api_key(self, session, user_id):  # noqa: ANN001, ANN202
            return ApiCredential(
                api_key="ark-key-123456",
                status="active",
                base_url="https://ark.cn-beijing.volces.com/api/v3",
                model="doubao-1-5-pro-32k-250115",
            )

        async def mark_invalid(self, user_id):  # noqa: ANN001, ANN202
            return False

    monkeypatch.setattr(mod, "LLMClient", _CapturingLLM)
    agent = CopilotAgent(tool_port=_FakeTools(), credentials=_Creds())

    events = [
        ev
        async for ev in agent.stream_turn(
            session=object(),
            user_id=uuid.uuid4(),
            module_key="cleaning",
            system_prompt="sys",
            history=[],
            user_message="hi",
        )
    ]
    assert events[-1]["event"] == "done"
    assert captured[0]["base_url"] == "https://ark.cn-beijing.volces.com/api/v3"
    assert captured[0]["model"] == "doubao-1-5-pro-32k-250115"


async def test_copilot_agent_emits_action_card_events_and_done_payload(monkeypatch) -> None:
    recorder = _SpanRecorder()
    monkeypatch.setattr(core_tracing, "_DEFAULT_RECORDER", recorder)

    card = {
        "action_id": "act-123",
        "action_type": "rerun_badcases",
        "title": "发起 Badcase 专项重跑（3 题）",
        "summary": "调高 top_k 后回归",
        "status": "pending",
        "risk_level": "medium",
        "payload": {"scope": "both", "top_k": 8},
        "preview": {"matched_count": 3},
    }

    class _ActionTools(_FakeTools):
        async def execute(self, name: str, arguments: dict[str, Any]) -> CopilotToolResult:
            self.calls.append((name, arguments))
            return CopilotToolResult(
                summary="已生成确认卡片",
                data={"action_card": card},
                action_cards=(card,),
            )

    llm = _FakeLLM(
        [
            LLMResponse(
                content="",
                usage=LLMUsage(10, 5),
                model="deepseek-chat",
                latency_ms=10,
                tool_calls=(
                    LLMToolCall(id="c1", name="propose_rerun_badcases", arguments='{"top_k":8}'),
                ),
            ),
            LLMResponse(
                content="已为您准备重跑卡片，请确认后执行。",
                usage=LLMUsage(20, 8),
                model="deepseek-chat",
                latency_ms=12,
                tool_calls=(),
            ),
        ]
    )
    agent = CopilotAgent(tool_port=_ActionTools(), llm=llm)  # type: ignore[arg-type]

    events = [
        ev
        async for ev in agent.stream_turn(
            session=None,
            user_id=None,
            module_key="rag_evaluation",
            system_prompt="评测助手",
            history=[],
            user_message="帮我重跑 badcase",
        )
    ]

    action_events = [e for e in events if e["event"] == "action_card"]
    assert len(action_events) == 1
    assert action_events[0]["data"]["action_id"] == "act-123"
    assert events[-1]["event"] == "done"
    assert len(events[-1]["data"]["action_cards"]) == 1
    root_span = [s for s in recorder.spans if s.span_kind == "agent"][0]
    assert root_span.attributes["copilot.action_card_count"] == 1


async def test_copilot_agent_forwards_probe_report_on_tool_result(monkeypatch) -> None:
    recorder = _SpanRecorder()
    monkeypatch.setattr(core_tracing, "_DEFAULT_RECORDER", recorder)

    probe_report = {
        "item_key": "Q-001",
        "winner_label": "方案 B",
        "variants": [{"label": "方案 B", "scores": {"answer_correctness": 0.9}}],
    }

    class _ProbeTools(_FakeTools):
        async def execute(self, name: str, arguments: dict[str, Any]) -> CopilotToolResult:
            self.calls.append((name, arguments))
            return CopilotToolResult(
                summary="已完成 1 组 Playground 实测",
                data={"probe_report": probe_report},
                probe_report=probe_report,
            )

    llm = _FakeLLM(
        [
            LLMResponse(
                content="",
                usage=LLMUsage(10, 5),
                model="deepseek-chat",
                latency_ms=10,
                tool_calls=(
                    LLMToolCall(
                        id="c1", name="run_playground_probe", arguments='{"item_id_or_key":"Q-001"}'
                    ),
                ),
            ),
            LLMResponse(
                content="实测对比表明方案 B 更优。",
                usage=LLMUsage(20, 8),
                model="deepseek-chat",
                latency_ms=12,
                tool_calls=(),
            ),
        ]
    )
    agent = CopilotAgent(tool_port=_ProbeTools(), llm=llm)  # type: ignore[arg-type]

    events = [
        ev
        async for ev in agent.stream_turn(
            session=None,
            user_id=None,
            module_key="rag_evaluation",
            system_prompt="评测助手",
            history=[],
            user_message="试跑一组参数看看效果",
        )
    ]

    tool_res_events = [e for e in events if e["event"] == "tool_result"]
    assert len(tool_res_events) == 1
    assert tool_res_events[0]["data"]["probe_report"] == probe_report
    assert events[-1]["event"] == "done"
    assert events[-1]["data"]["tool_calls"][0]["probe_report"] == probe_report


async def test_copilot_agent_true_token_streaming_with_tools(monkeypatch) -> None:
    import json

    import httpx

    from app.core.llm import LLMClient

    recorder = _SpanRecorder()
    monkeypatch.setattr(core_tracing, "_DEFAULT_RECORDER", recorder)

    def _sse(objs: list[dict[str, Any]]) -> bytes:
        body = "".join(f"data: {json.dumps(o, ensure_ascii=False)}\n\n" for o in objs)
        return (body + "data: [DONE]\n\n").encode("utf-8")

    turn_idx = 0
    sse_turn_1 = _sse(
        [
            {
                "model": "deepseek-chat",
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "tc1",
                                    "function": {"name": "get_run_", "arguments": "{"},
                                }
                            ]
                        }
                    }
                ],
            },
            {
                "model": "deepseek-chat",
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {"index": 0, "function": {"name": "summary", "arguments": "}"}}
                            ]
                        }
                    }
                ],
            },
            {
                "model": "deepseek-chat",
                "choices": [],
                "usage": {"prompt_tokens": 12, "completion_tokens": 6},
            },
        ]
    )
    sse_turn_2 = _sse(
        [
            {"model": "deepseek-chat", "choices": [{"delta": {"content": "方案"}}]},
            {"model": "deepseek-chat", "choices": [{"delta": {"content": "一："}}]},
            {"model": "deepseek-chat", "choices": [{"delta": {"content": "调大 top_k"}}]},
            {
                "model": "deepseek-chat",
                "choices": [],
                "usage": {"prompt_tokens": 24, "completion_tokens": 11},
            },
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal turn_idx
        turn_idx += 1
        return httpx.Response(200, content=sse_turn_1 if turn_idx == 1 else sse_turn_2)

    tools = _FakeTools()
    llm = LLMClient(
        base_url="https://api.example.com/v1",
        api_key="sk-test-streaming-1234",
        model="deepseek-chat",
        transport=httpx.MockTransport(handler),
    )
    agent = CopilotAgent(tool_port=tools, llm=llm)

    events = [
        ev
        async for ev in agent.stream_turn(
            session=None,
            user_id=uuid.uuid4(),
            module_key="rag_evaluation",
            system_prompt="评测助手",
            history=[],
            user_message="给我建议",
            max_steps=4,
        )
    ]

    names = [e["event"] for e in events]
    assert names == [
        "tool_start",
        "tool_result",
        "token",
        "token",
        "token",
        "citations",
        "done",
    ]
    tokens = [e["data"]["text"] for e in events if e["event"] == "token"]
    assert tokens == ["方案", "一：", "调大 top_k"]
    assert events[-1]["data"]["content"] == "方案一：调大 top_k"
    assert events[-1]["data"]["token_usage"] == {"input": 36, "output": 17, "total": 53}
    assert tools.calls == [("get_run_summary", {})]


async def test_copilot_agent_streaming_fallback_records_usage() -> None:
    import json

    import httpx

    from app.core.llm import LLMClient

    turn_idx = 0
    fb_objs = [
        {"model": "qwen-plus", "choices": [{"delta": {"content": "降级"}}]},
        {"model": "qwen-plus", "choices": [{"delta": {"content": "流式总结"}}]},
        {
            "model": "qwen-plus",
            "choices": [],
            "usage": {"prompt_tokens": 18, "completion_tokens": 9},
        },
    ]
    sse_fallback = (
        "".join(f"data: {json.dumps(o, ensure_ascii=False)}\n\n" for o in fb_objs)
        + "data: [DONE]\n\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal turn_idx
        turn_idx += 1
        if turn_idx == 1:
            return httpx.Response(400, json={"error": {"message": "tools is not supported"}})
        return httpx.Response(200, content=sse_fallback.encode("utf-8"))

    tools = _FakeTools()
    llm = LLMClient(
        base_url="https://api.example.com/v1",
        api_key="sk-test-fallback-1234",
        model="qwen-plus",
        transport=httpx.MockTransport(handler),
    )
    agent = CopilotAgent(tool_port=tools, llm=llm)

    events = [
        ev
        async for ev in agent.stream_turn(
            session=None,
            user_id=None,
            module_key="cleaning",
            system_prompt="清洗助手",
            history=[],
            user_message="总结质量",
        )
    ]

    assert tools.fallback_called is True
    assert [e["data"]["text"] for e in events if e["event"] == "token"] == ["降级", "流式总结"]
    assert events[-1]["event"] == "done"
    assert events[-1]["data"]["content"] == "降级流式总结"
    assert events[-1]["data"]["token_usage"] == {"input": 18, "output": 9, "total": 27}
    assert events[-1]["data"]["model"] == "qwen-plus"


async def test_copilot_agent_forwards_export_artifact_on_tool_result() -> None:
    artifact = {
        "datasource_id": str(uuid.uuid4()),
        "datasource_name": "售后清洗库",
        "format": "md",
        "matched_count": 12,
        "export_count": 12,
        "filename": "cleaned-data-20261221.md",
    }

    class _ExportTools(_FakeTools):
        async def execute(self, name: str, arguments: dict[str, Any]) -> CopilotToolResult:
            self.calls.append((name, arguments))
            return CopilotToolResult(
                summary="已生成导出卡片（Markdown (.md)）：命中 12 条，可导出 12 条",
                data={"format": "md", "matched_count": 12},
                export_artifact=artifact,
            )

    llm = _FakeLLM(
        [
            LLMResponse(
                content="",
                usage=LLMUsage(10, 5),
                model="deepseek-chat",
                latency_ms=10,
                tool_calls=(
                    LLMToolCall(id="e1", name="export_cleaned_data", arguments='{"format":"md"}'),
                ),
            ),
            LLMResponse(
                content="已生成 Markdown 导出卡片，请点击下载。",
                usage=LLMUsage(20, 8),
                model="deepseek-chat",
                latency_ms=12,
                tool_calls=(),
            ),
        ]
    )
    agent = CopilotAgent(tool_port=_ExportTools(), llm=llm)  # type: ignore[arg-type]

    events = [
        ev
        async for ev in agent.stream_turn(
            session=None,
            user_id=None,
            module_key="cleaning",
            system_prompt="清洗助手",
            history=[],
            user_message="导出成 md",
        )
    ]

    tool_res_events = [e for e in events if e["event"] == "tool_result"]
    assert len(tool_res_events) == 1
    assert tool_res_events[0]["data"]["export_artifact"] == artifact
    assert events[-1]["event"] == "done"
    assert events[-1]["data"]["tool_calls"][0]["export_artifact"] == artifact


async def test_copilot_agent_max_steps_warns_when_no_action_card_created() -> None:
    class _CaptureStreamLLM(_FakeLLM):
        def __init__(self, responses: list[Any], stream_chunks: list[str]) -> None:
            super().__init__(responses, stream_chunks=stream_chunks)
            self.stream_messages: list[list[dict[str, Any]]] = []

        async def stream(self, messages, *, model=None, temperature=None):  # noqa: ANN001, ANN202
            self.stream_messages.append(list(messages))
            for ch in self._stream_chunks:
                yield ch

    loop_resp = LLMResponse(
        content="",
        usage=LLMUsage(5, 5),
        model="m",
        latency_ms=5,
        tool_calls=(LLMToolCall(id="c1", name="get_run_summary", arguments="{}"),),
    )
    llm = _CaptureStreamLLM([loop_resp], stream_chunks=["已达", "步数上限"])
    agent = CopilotAgent(tool_port=_FakeTools(), llm=llm)  # type: ignore[arg-type]

    events = [
        ev
        async for ev in agent.stream_turn(
            session=None,
            user_id=None,
            module_key="cleaning",
            system_prompt="清洗助手",
            history=[],
            user_message="帮我生成卡片",
            max_steps=1,
        )
    ]
    assert events[-1]["event"] == "done"
    assert events[-1]["data"]["action_cards"] == []
    final_prompt = llm.stream_messages[0][-1]["content"]
    assert "尚未调用或未成功生成任何确认动作卡片" in final_prompt
    assert "严禁声称「已生成确认卡片」" in final_prompt
