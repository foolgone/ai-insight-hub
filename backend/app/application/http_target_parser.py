"""通用外部 HTTP Target 协议解析、模板渲染、路径提取、SSE 聚合与脱敏工具（Phase 4 1A）。

设计约束（AGENTS.md 分层规则）：
- 本模块处于 ``app/application`` 层，**仅依赖 Python 标准库**；
- 禁止访问数据库、FastAPI、httpx 或 ``app/services``。
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

_TOKEN_SEG_RE = re.compile(r"([^[.\]]+)|\[(\d+|\*)\]")
_PLACEHOLDER_EXACT_RE = re.compile(r"^\{\{\s*([a-zA-Z0-9_]+)\s*\}\}$")
_PLACEHOLDER_ANY_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")

TARGET_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "preset_type": "dify",
        "label": "Dify 对话/Workflow API",
        "description": "适配 Dify `/v1/chat-messages`，默认 SSE 流式或阻塞 JSON，自动提取引用片段。",
        "http_method": "POST",
        "request_template": {
            "inputs": {},
            "query": "{{query}}",
            "response_mode": "streaming",
            "user": "ai-insight-hub-eval",
        },
        "response_format": "sse",
        "answer_path": "answer",
        "contexts_path": "metadata.retriever_resources",
        "context_field_map": {
            "content": "content",
            "document_id": "document_id",
            "chunk_id": "segment_id",
            "title": "document_name",
            "score": "score",
        },
        "sse_event_filter": None,
        "header_hints": ["Authorization: Bearer app-xxxx"],
    },
    {
        "preset_type": "fastgpt",
        "label": "FastGPT 对话 API",
        "description": "适配 FastGPT OpenAI 兼容 `/api/v1/chat/completions`（含 detail 引用扩展）。",
        "http_method": "POST",
        "request_template": {
            "chatId": "eval-session",
            "stream": False,
            "detail": True,
            "messages": [{"role": "user", "content": "{{query}}"}],
        },
        "response_format": "json",
        "answer_path": "choices[0].message.content",
        "contexts_path": "responseData[0].quoteList",
        "context_field_map": {
            "content": "q",
            "document_id": "collectionId",
            "chunk_id": "id",
            "title": "sourceName",
            "score": "score",
        },
        "sse_event_filter": None,
        "header_hints": ["Authorization: Bearer fastgpt-xxxx"],
    },
    {
        "preset_type": "weknora",
        "label": "WeKnora Agent Chat API",
        "description": (
            "适配外部 WeKnora `/api/v1/knowledge-chat/{session_id}` SSE 问答端点" "（自动提取最终答复与引用片段）。"
        ),
        "http_method": "POST",
        "request_template": {
            "query": "{{query}}",
            "knowledge_base_ids": ["<your-kb-id>"],
        },
        "response_format": "sse",
        "answer_path": "data.final_content",
        "contexts_path": "data.references",
        "context_field_map": {
            "content": "content",
            "document_id": "knowledge_id",
            "chunk_id": "id",
            "title": "knowledge_title",
            "score": "score",
        },
        "sse_event_filter": None,
        "header_hints": ["Authorization: Bearer <token>", "X-API-Key: your-key"],
    },
    {
        "preset_type": "openai_compatible",
        "label": "OpenAI 兼容 Chat Completions",
        "description": "通用 `/v1/chat/completions` 纯黑盒或附带 citations 扩展返回。",
        "http_method": "POST",
        "request_template": {
            "model": "default",
            "stream": False,
            "messages": [{"role": "user", "content": "{{query}}"}],
        },
        "response_format": "json",
        "answer_path": "choices[0].message.content",
        "contexts_path": "citations",
        "context_field_map": {},
        "sse_event_filter": None,
        "header_hints": ["Authorization: Bearer sk-xxxx"],
    },
    {
        "preset_type": "custom",
        "label": "自定义 HTTP RAG 接口",
        "description": "自由配置请求体模板、JSONPath 提取路径与响应格式（JSON / SSE）。",
        "http_method": "POST",
        "request_template": {
            "query": "{{query}}",
        },
        "response_format": "json",
        "answer_path": "answer",
        "contexts_path": "contexts",
        "context_field_map": {},
        "sse_event_filter": None,
        "header_hints": ["Authorization: Bearer <token>"],
    },
)


def mask_header_value(value: str) -> str:
    """脱敏 Header 值：保留前缀方案（如 Bearer ），仅暴露末 4 位。"""
    text = str(value or "").strip()
    if not text:
        return "****"
    prefix = ""
    secret = text
    if " " in text:
        scheme, rest = text.split(" ", 1)
        if scheme.lower() in {"bearer", "basic", "token"} and rest.strip():
            prefix = f"{scheme} "
            secret = rest.strip()
    if len(secret) <= 6:
        return f"{prefix}****"
    return f"{prefix}****{secret[-4:]}"


def build_header_preview(headers: Mapping[str, str] | None) -> list[dict[str, str]]:
    """生成仅含键名与脱敏掩码的预览列表。"""
    if not headers:
        return []
    preview: list[dict[str, str]] = []
    for key, val in headers.items():
        clean_key = str(key).strip()
        if not clean_key:
            continue
        preview.append({"key": clean_key, "masked": mask_header_value(str(val))})
    return preview


def render_request_template(
    template: Any,
    *,
    query: str,
    top_k: int | None = None,
    history: Sequence[Mapping[str, Any]] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> Any:
    """递归渲染请求体模板，安全替换 ``{{query}}`` / ``{{top_k}}`` / ``{{history}}`` 等占位符。"""
    variables: dict[str, Any] = {
        "query": query,
        "top_k": top_k if top_k is not None else 5,
        "history": list(history or []),
    }
    if extra:
        for key, val in extra.items():
            variables[str(key)] = val

    if isinstance(template, Mapping):
        return {
            str(k): render_request_template(
                v, query=query, top_k=top_k, history=history, extra=extra
            )
            for k, v in template.items()
        }
    if isinstance(template, list):
        return [
            render_request_template(item, query=query, top_k=top_k, history=history, extra=extra)
            for item in template
        ]
    if isinstance(template, str):
        exact = _PLACEHOLDER_EXACT_RE.match(template)
        if exact:
            name = exact.group(1)
            if name in variables:
                return variables[name]

        def _replace(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in variables:
                return match.group(0)
            val = variables[name]
            if isinstance(val, (dict, list)):
                return json.dumps(val, ensure_ascii=False)
            return str(val)

        return _PLACEHOLDER_ANY_RE.sub(_replace, template)
    return template


def _tokenize_path(path: str) -> list[str | int]:
    cleaned = (path or "").strip()
    if cleaned.startswith("$."):
        cleaned = cleaned[2:]
    elif cleaned == "$":
        return []
    tokens: list[str | int] = []
    for match in _TOKEN_SEG_RE.finditer(cleaned):
        key_part, idx_part = match.groups()
        if key_part is not None:
            tokens.append(key_part)
        elif idx_part is not None:
            tokens.append("*" if idx_part == "*" else int(idx_part))
    return tokens


def _walk_path(node: Any, tokens: Sequence[str | int]) -> Any:
    if not tokens:
        return node
    head = tokens[0]
    rest = tokens[1:]
    if head == "*":
        if not isinstance(node, list):
            return None
        collected = []
        for item in node:
            val = _walk_path(item, rest)
            if val is not None:
                collected.append(val)
        return collected
    if isinstance(head, int):
        if not isinstance(node, list) or head < 0 or head >= len(node):
            return None
        return _walk_path(node[head], rest)
    if isinstance(node, Mapping):
        if head not in node:
            return None
        return _walk_path(node[head], rest)
    return None


def extract_by_path(data: Any, path: str | None) -> Any:
    """按轻量点号/下标路径从响应 JSON 中取值（支持 ``choices[0].message.content`` 与 ``[*]``）。"""
    if data is None or not path or not path.strip():
        return None
    tokens = _tokenize_path(path)
    if not tokens:
        return data
    return _walk_path(data, tokens)


def parse_sse_stream(
    raw_text: str,
    *,
    answer_path: str,
    contexts_path: str | None = None,
    sse_event_filter: str | None = None,
) -> tuple[str | None, Any, list[dict[str, Any]]]:
    """解析 SSE 流式响应，聚合文本分片并捕获最终引用上下文。

    返回 ``(answer_text, raw_contexts, events_sample)``。
    """
    answer_chunks: list[str] = []
    latest_contexts: Any = None
    events_sample: list[dict[str, Any]] = []

    current_event: str | None = None
    data_lines: list[str] = []

    def _flush_event() -> None:
        nonlocal current_event, data_lines, latest_contexts
        if not data_lines:
            current_event = None
            return
        raw_data = "\n".join(data_lines).strip()
        event_name = current_event
        current_event = None
        data_lines = []
        if not raw_data or raw_data == "[DONE]":
            return
        try:
            parsed = json.loads(raw_data)
        except json.JSONDecodeError:
            return
        if not isinstance(parsed, Mapping):
            return

        if len(events_sample) < 5:
            events_sample.append({"event": event_name or parsed.get("event"), "keys": list(parsed)})

        effective_event = event_name or (
            str(parsed.get("event")) if parsed.get("event") is not None else None
        )
        if contexts_path:
            ctx_val = extract_by_path(parsed, contexts_path)
            if ctx_val not in (None, [], {}):
                latest_contexts = ctx_val

        if sse_event_filter and effective_event != sse_event_filter:
            return

        chunk = extract_by_path(parsed, answer_path)
        if isinstance(chunk, str) and chunk:
            answer_chunks.append(chunk)
        elif isinstance(chunk, (int, float)):
            answer_chunks.append(str(chunk))

    for line in (raw_text or "").splitlines():
        stripped = line.rstrip("\r")
        if not stripped:
            _flush_event()
            continue
        if stripped.startswith(":"):
            continue
        if stripped.startswith("event:"):
            current_event = stripped[6:].strip() or None
        elif stripped.startswith("data:"):
            data_lines.append(stripped[5:].lstrip())

    _flush_event()
    answer = "".join(answer_chunks) if answer_chunks else None
    return answer, latest_contexts, events_sample


def _pick_first_str(item: Mapping[str, Any], keys: Sequence[str]) -> str | None:
    for key in keys:
        if not key:
            continue
        val = item.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return None


def _pick_first_float(item: Mapping[str, Any], keys: Sequence[str]) -> float | None:
    for key in keys:
        if not key:
            continue
        val = item.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
        if isinstance(val, str) and val.strip():
            try:
                return float(val.strip())
            except ValueError:
                continue
    return None


def normalize_contexts(
    raw_contexts: Any,
    field_map: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """将各种外部引用结构容错标准化为 ``[{document_id, chunk_id, title, content, score, rank, metadata}]``。"""
    if raw_contexts is None:
        return []
    if isinstance(raw_contexts, Mapping):
        items: list[Any] = [raw_contexts]
    elif isinstance(raw_contexts, list):
        items = raw_contexts
    else:
        text = str(raw_contexts).strip()
        items = [text] if text else []

    fmap = {str(k): str(v).strip() for k, v in (field_map or {}).items() if v}
    content_keys = [
        fmap.get("content", ""),
        "content",
        "text",
        "page_content",
        "segment",
        "chunk",
        "q",
    ]
    doc_keys = [
        fmap.get("document_id", ""),
        "document_id",
        "doc_id",
        "knowledge_id",
        "collectionId",
    ]
    chunk_keys = [fmap.get("chunk_id", ""), "chunk_id", "segment_id", "id"]
    title_keys = [
        fmap.get("title", ""),
        "title",
        "document_name",
        "knowledge_title",
        "sourceName",
        "source",
    ]
    score_keys = [fmap.get("score", ""), "score", "similarity", "rerank_score"]

    normalized: list[dict[str, Any]] = []
    for entry in items:
        if isinstance(entry, str):
            text = entry.strip()
            if not text:
                continue
            normalized.append(
                {
                    "document_id": None,
                    "chunk_id": None,
                    "title": None,
                    "content": text,
                    "score": None,
                    "rank": len(normalized) + 1,
                    "metadata": {},
                }
            )
            continue
        if isinstance(entry, Mapping):
            content = _pick_first_str(entry, content_keys)
            if not content:
                continue
            normalized.append(
                {
                    "document_id": _pick_first_str(entry, doc_keys),
                    "chunk_id": _pick_first_str(entry, chunk_keys),
                    "title": _pick_first_str(entry, title_keys),
                    "content": content,
                    "score": _pick_first_float(entry, score_keys),
                    "rank": len(normalized) + 1,
                    "metadata": {
                        str(k): v
                        for k, v in entry.items()
                        if k not in {"content", "text", "page_content"}
                    },
                }
            )
    return normalized


__all__ = [
    "TARGET_PRESETS",
    "build_header_preview",
    "extract_by_path",
    "mask_header_value",
    "normalize_contexts",
    "parse_sse_stream",
    "render_request_template",
]
