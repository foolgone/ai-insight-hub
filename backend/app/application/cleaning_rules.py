"""确定性数据清洗规则引擎（application 层纯函数，无 FastAPI / DB 依赖）。

职责：
1. 字段探测与自动列映射（CSV / JSON / 已转文本的表格数据）
2. 确定性规则解析（0 Token 抽取 user_message / ai_response / timestamp / dialogue_id）
3. 正则 PII 脱敏（手机号 / 身份证 / 邮箱 / 银行卡）并保留脱敏前原文
4. 精确 + 近似去重（支持 ``mark`` 仅打标 与 ``drop`` 自动剔除 两种策略）
"""
from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Mapping
from typing import Any, Literal

from app.agents.tools import cleaning_tools

# 常见中英文列名别名表（按优先级排序，全小写比对）
_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "user_message": (
        "user_message",
        "user",
        "question",
        "query",
        "customer_message",
        "buyer_message",
        "input",
        "prompt",
        "用户消息",
        "用户问题",
        "买家问题",
        "客户问题",
        "提问",
        "问题",
        "客户",
    ),
    "ai_response": (
        "ai_response",
        "assistant",
        "answer",
        "response",
        "reply",
        "agent_response",
        "agent_reply",
        "output",
        "客服回复",
        "回复",
        "回答",
        "坐席回复",
        "机器人回复",
        "答案",
        "客服",
    ),
    "timestamp": (
        "timestamp",
        "created_at",
        "time",
        "date",
        "datetime",
        "send_time",
        "时间",
        "创建时间",
        "对话时间",
        "发送时间",
    ),
    "dialogue_id": (
        "dialogue_id",
        "session_id",
        "conversation_id",
        "chat_id",
        "id",
        "会话id",
        "对话id",
        "编号",
        "序号",
    ),
}

_PII_PATTERNS: dict[str, tuple[re.Pattern[str], str]] = {
    "phone": (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "[手机号已脱敏]"),
    "id_card": (
        re.compile(
            r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}"
            r"(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
        ),
        "[身份证已脱敏]",
    ),
    "email": (
        re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        "[邮箱已脱敏]",
    ),
    "bank_card": (
        re.compile(r"(?<!\d)(?:62|4\d|5[1-5])\d{14,17}(?!\d)"),
        "[银行卡已脱敏]",
    ),
}


def suggest_field_mapping(columns: list[str]) -> dict[str, str]:
    """根据列名列表自动推断 ``user_message / ai_response / timestamp / dialogue_id`` 映射。"""
    normalized = {col.strip().lower(): col for col in columns if col and col.strip()}
    mapping: dict[str, str] = {}
    used: set[str] = set()

    for target, aliases in _FIELD_ALIASES.items():
        # 1) 精确匹配
        matched = None
        for alias in aliases:
            if alias in normalized and normalized[alias] not in used:
                matched = normalized[alias]
                break
        # 2) 包含匹配（兜底，如 "客户咨询内容"）
        if matched is None:
            for col_lower, col_orig in normalized.items():
                if col_orig in used:
                    continue
                if any(alias in col_lower for alias in aliases if len(alias) >= 2):
                    matched = col_orig
                    break
        if matched is not None:
            mapping[target] = matched
            used.add(matched)
    return mapping


def parse_structured_records(
    raw_text: str, data_type: str
) -> tuple[list[str], list[dict[str, Any]]]:
    """将 CSV / JSON 原始文本解析为 ``(columns, rows)``；非表格格式返回空列表。"""
    fmt = (data_type or "").lower()
    if fmt == "json":
        try:
            loaded = json.loads(raw_text)
        except json.JSONDecodeError:
            return [], []
        items: list[Any]
        if isinstance(loaded, list):
            items = loaded
        elif isinstance(loaded, dict):
            for key in ("dialogues", "items", "records", "data"):
                if isinstance(loaded.get(key), list):
                    items = loaded[key]
                    break
            else:
                items = [loaded]
        else:
            return [], []
        dict_rows = [row for row in items if isinstance(row, dict)]
        if not dict_rows:
            return [], []
        columns: list[str] = []
        seen: set[str] = set()
        for row in dict_rows[:50]:
            for k in row.keys():
                ks = str(k)
                if ks not in seen:
                    seen.add(ks)
                    columns.append(ks)
        return columns, dict_rows

    if fmt in ("csv", "xlsx", "xls"):
        # XLSX 在 parsers.py 落库时已转为 CSV 风格文本或可直接由 csv.DictReader 解析
        text = raw_text.lstrip("\ufeff")
        if not text.strip():
            return [], []
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            return [], []
        columns = [str(c).strip() for c in reader.fieldnames if c is not None and str(c).strip()]
        if len(columns) < 2:
            return [], []
        rows: list[dict[str, Any]] = []
        for raw_row in reader:
            cleaned_row = {
                str(k).strip(): ("" if v is None else str(v))
                for k, v in raw_row.items()
                if k is not None and str(k).strip()
            }
            if any(val.strip() for val in cleaned_row.values()):
                rows.append(cleaned_row)
        return columns, rows

    return [], []


def inspect_columns(raw_text: str, data_type: str, *, sample_size: int = 5) -> dict[str, Any]:
    """探测文件表头、推荐列映射与前 N 行样本。"""
    columns, rows = parse_structured_records(raw_text, data_type)
    suggested = suggest_field_mapping(columns) if columns else {}
    return {
        "columns": columns,
        "suggested_mapping": suggested,
        "sample_rows": rows[:sample_size],
        "total_rows": len(rows),
        "structured": bool(columns and suggested.get("user_message")),
    }


def _heuristic_quality_score(user_msg: str, ai_resp: str, issues: list[str]) -> float:
    """规则解析时的基础质量分（0–100，确定性可复现）。"""
    score = 100.0
    if not user_msg.strip():
        score -= 40.0
    elif len(user_msg.strip()) < 3:
        score -= 10.0
    if not ai_resp.strip():
        score -= 25.0
    elif len(ai_resp.strip()) < 3:
        score -= 10.0
    if "missing_timestamp" in issues:
        score -= 5.0
    if "duplicate" in issues:
        score -= 15.0
    return max(0.0, min(100.0, score))


def extract_dialogues_by_rules(
    raw_text: str,
    data_type: str,
    *,
    field_mapping: Mapping[str, str] | None = None,
    normalize_text: bool = True,
    sample_limit: int | None = None,
) -> list[dict[str, Any]] | None:
    """按列映射确定性抽取对话列表；若无法解析结构化列则返回 ``None``（调用方可回退 LLM）。"""
    columns, rows = parse_structured_records(raw_text, data_type)
    if not columns or not rows:
        return None

    mapping = dict(suggest_field_mapping(columns))
    if field_mapping:
        for key, col in field_mapping.items():
            if col:
                mapping[key] = col

    user_col = mapping.get("user_message")
    if not user_col or user_col not in columns:
        return None

    ai_col = mapping.get("ai_response")
    ts_col = mapping.get("timestamp")
    id_col = mapping.get("dialogue_id")

    target_rows = rows[:sample_limit] if sample_limit is not None else rows
    dialogues: list[dict[str, Any]] = []

    for index, row in enumerate(target_rows, start=1):
        raw_user = str(row.get(user_col) or "")
        raw_ai = str(row.get(ai_col) or "") if ai_col else ""
        if normalize_text:
            user_msg = cleaning_tools.normalize_text(raw_user)
            ai_resp = cleaning_tools.normalize_text(raw_ai)
        else:
            user_msg = raw_user.strip()
            ai_resp = raw_ai.strip()

        raw_ts = str(row.get(ts_col) or "").strip() if ts_col else ""
        extracted_ts = cleaning_tools.extract_timestamp(raw_ts) if raw_ts else None
        ts_val = extracted_ts or (raw_ts if raw_ts else None)

        raw_id = str(row.get(id_col) or "").strip() if id_col else ""
        dialogue_id = raw_id or str(index)

        issues: list[str] = []
        if not user_msg:
            issues.append("empty_user_message")
        if not ai_resp:
            issues.append("empty_ai_response")
        if not ts_val:
            issues.append("missing_timestamp")

        dialogues.append(
            {
                "dialogue_id": dialogue_id,
                "source_order": index,
                "timestamp": ts_val,
                "user_message": user_msg,
                "ai_response": ai_resp,
                "quality_score": _heuristic_quality_score(user_msg, ai_resp, issues),
                "issues": issues,
                "source": "rule_parser",
            }
        )

    return dialogues


def redact_pii(text: str, *, rules: Mapping[str, bool]) -> tuple[str, list[str]]:
    """对文本执行正则 PII 脱敏，返回 ``(脱敏后文本, 命中的规则类型列表)``。"""
    if not text:
        return text, []
    result = text
    hits: list[str] = []
    for rule_name, enabled in rules.items():
        if not enabled:
            continue
        spec = _PII_PATTERNS.get(rule_name)
        if spec is None:
            continue
        pattern, replacement = spec
        new_text, count = pattern.subn(replacement, result)
        if count > 0:
            result = new_text
            hits.append(rule_name)
    return result, hits


def apply_pii_redaction(dialogues: list[dict[str, Any]], *, rules: Mapping[str, bool]) -> int:
    """对对话列表执行 PII 脱敏；命中时保留 ``original_*`` 原文并打标，返回脱敏条数。"""
    if not any(rules.values()):
        return 0
    redacted_count = 0
    for item in dialogues:
        orig_u = str(item.get("user_message") or "")
        orig_a = str(item.get("ai_response") or "")
        new_u, hits_u = redact_pii(orig_u, rules=rules)
        new_a, hits_a = redact_pii(orig_a, rules=rules)
        all_hits = list(dict.fromkeys([*hits_u, *hits_a]))
        if all_hits:
            item.setdefault("original_user_message", orig_u)
            item.setdefault("original_ai_response", orig_a)
            item["user_message"] = new_u
            item["ai_response"] = new_a
            issues = item.setdefault("issues", [])
            if "pii_redacted" not in issues:
                issues.append("pii_redacted")
            for hit in all_hits:
                tag = f"pii:{hit}"
                if tag not in issues:
                    issues.append(tag)
            redacted_count += 1
    return redacted_count


def deduplicate_dialogues(
    dialogues: list[dict[str, Any]],
    *,
    mode: Literal["mark", "drop"] = "mark",
    threshold: float = 0.95,
    max_items: int = 2000,
) -> tuple[list[dict[str, Any]], int]:
    """精确 + 近似去重：``mark`` 仅打 ``duplicate`` 标签；``drop`` 直接剔除重复项。"""
    if len(dialogues) < 2:
        return dialogues, 0

    dup_indices: set[int] = set()

    # 1) O(n) 精确去重（user_message + ai_response 归一化完全一致）
    seen_exact: dict[tuple[str, str], int] = {}
    for idx, item in enumerate(dialogues):
        key = (
            str(item.get("user_message") or "").strip().lower(),
            str(item.get("ai_response") or "").strip().lower(),
        )
        if key in seen_exact and (key[0] or key[1]):
            dup_indices.add(idx)
        else:
            seen_exact[key] = idx

    # 2) 近似去重（仅在条数 ≤ max_items 时运行，防止 O(n²) 拖死）
    if len(dialogues) <= max_items:
        pairs = cleaning_tools.detect_duplicates(dialogues, threshold=threshold)
        for _first, dup_idx in pairs:
            dup_indices.add(dup_idx)

    if mode == "drop":
        kept = [item for idx, item in enumerate(dialogues) if idx not in dup_indices]
        return kept, len(dup_indices)

    marked = 0
    for idx in sorted(dup_indices):
        issues = dialogues[idx].setdefault("issues", [])
        if "duplicate" not in issues:
            issues.append("duplicate")
            marked += 1
    return dialogues, marked


__all__ = [
    "apply_pii_redaction",
    "deduplicate_dialogues",
    "extract_dialogues_by_rules",
    "inspect_columns",
    "parse_structured_records",
    "redact_pii",
    "suggest_field_mapping",
]
