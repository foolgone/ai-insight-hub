"""平台 Copilot 工具端口（隔离 Agent 与具体业务 Service/ORM 仓储）。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class CopilotToolSpec:
    """暴露给 LLM 的工具元信息（对应 OpenAI function tool schema）。"""

    name: str
    label: str
    description: str
    parameters: dict[str, Any]

    def to_openai_tool(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass(frozen=True, slots=True)
class CopilotToolResult:
    """单次工具执行的确定性输出与证据引用。"""

    summary: str
    data: dict[str, Any]
    citations: tuple[dict[str, Any], ...] = ()
    action_cards: tuple[dict[str, Any], ...] = ()
    probe_report: dict[str, Any] | None = None
    export_artifact: dict[str, Any] | None = None
    is_error: bool = False


@runtime_checkable
class CopilotToolPort(Protocol):
    """模块级只读/诊断工具集合（实现位于 ``app/services/copilot/``）。"""

    def list_tools(self) -> tuple[CopilotToolSpec, ...]:
        """返回当前模块启用且允许暴露的工具声明。"""
        ...

    async def execute(self, name: str, arguments: dict[str, Any]) -> CopilotToolResult:
        """执行指定工具并返回结构化摘要、数据与证据引用。"""
        ...

    async def build_fallback_context(self) -> dict[str, Any]:
        """当上游第三方模型不支持原生 ``tools`` 时，预聚合确定性上下文快照。"""
        ...


__all__ = ["CopilotToolPort", "CopilotToolResult", "CopilotToolSpec"]
