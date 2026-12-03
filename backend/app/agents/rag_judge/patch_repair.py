"""RAG Judge 证据补丁修复（v1.2.4 / v1.2.5，拆分自 rag_judge_agent，P2-6）。"""
from __future__ import annotations

import json
from typing import Any

from app.agents.structured_output import StructuredOutputError, extract_json_text
from app.schemas.agents.rag_judge_evidence import (
    build_context_map,
    check_quote,
)
from app.schemas.agents.rag_judge_patch import EvidencePatch
from app.schemas.agents.rag_judge_patch_v125 import EvidencePatchV125


async def apply_evidence_patch(
    self: Any,
    initial: Any,
    *,
    schema: Any,
    quote_errors: list[dict[str, Any]],
    llm: Any,
    usage_collector: list[Any] | None,
) -> Any:
    assert self.contract_report is not None
    payload = self._active_input
    contexts = list(payload.contexts) if payload else []
    context_map = build_context_map(contexts)
    effective_claims: dict[str, Any] = {}
    for index, claim in enumerate(initial.claims, 1):
        effective = str(getattr(claim, "claim_id", None) or f"cl{index}")
        if effective in effective_claims:
            raise ValueError(f"duplicate effective claim_id: {effective}")
        effective_claims[effective] = claim
    error_ids = {str(item.get("claim_id")) for item in quote_errors}
    unknown = error_ids - set(effective_claims)
    if unknown:
        raise ValueError(f"quote error claim ids not found: {sorted(unknown)}")

    patch_payload = {
        "rules": [
            "只返回 fixes，不得输出其它字段。",
            "只允许修改被标记 claim 的 evidence_refs；不得修改 claim、claim_type、"
            "claim_subtype、support_status、is_contradictory、contradiction_with。",
            "每个 fix 必须给出完整的 evidence_refs replacement set。",
            "quote 必须是 context 的连续逐字子串，并直接支持该 claim 的谓词/条件/结论。",
            "conflict claim 必须给至少两条 distinct、non-nested quotes。",
            "找不到直接支持的连续 quote 时失败，不得用邻近无关 quote。",
        ],
        "claims": [
            {
                "claim_id": effective,
                "claim": claim.claim,
                "claim_type": claim.claim_type,
                "claim_subtype": claim.claim_subtype,
                "support_status": claim.support_status,
                "evidence_refs": [
                    {"context_id": ref.context_id, "quote": ref.quote}
                    for ref in claim.evidence_refs
                ],
            }
            for effective, claim in effective_claims.items()
            if effective in error_ids
        ],
        "quote_errors": quote_errors,
        "contexts": {key: value for key, value in context_map.items()},
    }
    messages = [
        {
            "role": "system",
            "content": (
                "你是 RAG Judge 的 evidence patch 修复器。"
                "只输出 JSON 对象，结构必须严格如下："
                '{"fixes":[{"claim_id":"cl1","evidence_refs":'
                '[{"context_id":"C1","quote":"context 连续原文"}]}]}。'
                f"示例：{self._patch_example()}"
            ),
        },
        {"role": "user", "content": json.dumps(patch_payload, ensure_ascii=False)},
    ]
    response = await llm.chat(
        messages,
        temperature=0.0,
        response_format={"type": "json_object"},
    )
    if usage_collector is not None:
        usage_collector.append(response.usage)
    try:
        patch = EvidencePatch.model_validate_json(extract_json_text(response.content))
    except Exception as exc:  # noqa: BLE001
        self._record_final_error("patch_schema_invalid", exc)
        raise StructuredOutputError(
            "evidence patch schema is invalid",
            original_output=str(response.content),
            raw_output=str(response.content),
            validation_errors=str(exc),
        ) from exc

    seen: set[str] = set()
    claim_by_id = {
        str(getattr(c, "claim_id", None) or f"cl{i}"): c for i, c in enumerate(initial.claims, 1)
    }
    for fix in patch.fixes:
        if fix.claim_id in seen:
            raise ValueError(f"duplicate patch claim_id: {fix.claim_id}")
        seen.add(fix.claim_id)
        if fix.claim_id not in error_ids or fix.claim_id not in claim_by_id:
            raise ValueError(f"patch claim_id not allowed: {fix.claim_id}")
        checks = [
            check_quote(
                quote=ref.quote,
                context_id=ref.context_id,
                context_map=context_map,
                claim_id=fix.claim_id,
            )
            for ref in fix.evidence_refs
        ]
        bad = [check for check in checks if not check.ok]
        if bad:
            raise ValueError(
                "patch quote invalid: "
                + "; ".join(f"{check.claim_id}:{check.error}" for check in bad)
            )
        original = claim_by_id[fix.claim_id]
        if (
            getattr(original, "claim_subtype", None) == "conflict"
            and getattr(original, "support_status", None) == "supported"
        ):
            quotes = {ref.quote.strip() for ref in fix.evidence_refs}
            if len(quotes) < 2 or any(
                left != right and (left in right or right in left)
                for left in quotes
                for right in quotes
            ):
                raise ValueError(
                    f"conflict claim {fix.claim_id} needs >=2 distinct non-nested quotes"
                )

    data = initial.model_dump(mode="json")
    by_effective = {
        str(claim.get("claim_id") or f"cl{index}"): index
        for index, claim in enumerate(data.get("claims") or [], 1)
    }
    for fix in patch.fixes:
        index = by_effective[fix.claim_id]
        data["claims"][index - 1]["evidence_refs"] = [
            ref.model_dump(mode="json") for ref in fix.evidence_refs
        ]
    merged = schema.model_validate(data)
    self.contract_report["repair_triggered"] = True
    self.contract_report["repair_count"] = 1
    self.contract_report["patch_applied_claims"] = sorted(seen)
    self.contract_report["patch_semantic_review_required"] = True
    return merged


def patch_error(
    self: Any,
    code: str,
    message: str,
    *,
    content: str | None = None,
    details: Any = None,
) -> None:
    validation_errors = (
        details
        if isinstance(details, str)
        else json.dumps(details, ensure_ascii=False)
        if details is not None
        else message
    )
    exc = StructuredOutputError(
        message,
        original_output=content,
        raw_output=content,
        validation_errors=validation_errors,
    )
    self._record_final_error(code, exc)
    raise exc


async def apply_evidence_patch_v125(
    self: Any,
    initial: Any,
    *,
    schema: Any,
    quote_errors: list[dict[str, Any]],
    llm: Any,
    usage_collector: list[Any] | None,
) -> Any:
    """v1.2.5: evidence-only patch with explicit refusal and full coverage."""
    assert self.contract_report is not None
    payload = self._active_input
    contexts = list(payload.contexts) if payload else []
    context_map = build_context_map(contexts)
    effective_claims: dict[str, Any] = {}
    for index, claim in enumerate(initial.claims, 1):
        effective = str(getattr(claim, "claim_id", None) or f"cl{index}")
        if effective in effective_claims:
            self._patch_error(
                "patch_incomplete",
                f"duplicate effective claim_id: {effective}",
            )
        effective_claims[effective] = claim
    error_ids = {str(item.get("claim_id")) for item in quote_errors}
    unknown = error_ids - set(effective_claims)
    if unknown:
        self._patch_error(
            "patch_incomplete",
            f"quote error claim ids not found: {sorted(unknown)}",
        )
    self.contract_report["patch_expected_claims"] = sorted(error_ids)

    patch_payload = {
        "rules": [
            "只返回 fixes 或 refusal 之一，不得同时输出。",
            "fixes 必须覆盖本次全部 quote 错误 claim；缺一个即 patch_incomplete。",
            "refusal.claim_ids 必须覆盖本次全部 quote 错误 claim；缺一个即 " "patch_refusal_incomplete。",
            "fixes 只允许修改 evidence_refs；不得修改 claim、claim_type、"
            "claim_subtype、support_status、is_contradictory、contradiction_with。",
            "unsupported / insufficient_evidence 可以返回 evidence_refs: []；"
            "supported 必须至少 1 条连续 quote。",
            "unsupported 的非空 refs 只能指向与 claim 冲突的原文；找不到就返回 [] " "或 refusal。",
            "修复 insufficient_evidence 时不得给 evidence_refs。",
            "quote 必须是 context 的连续逐字子串，并直接支持（或矛盾于）该 claim。",
            "conflict claim + supported 必须给至少两条 distinct、non-nested quotes。",
            "找不到直接支持的连续 quote 时返回 refusal，不得返回 null，不得伪造 quote。",
        ],
        "claims": [
            {
                "claim_id": effective,
                "claim": claim.claim,
                "claim_type": claim.claim_type,
                "claim_subtype": claim.claim_subtype,
                "support_status": claim.support_status,
                "evidence_refs": [
                    {"context_id": ref.context_id, "quote": ref.quote}
                    for ref in claim.evidence_refs
                ],
            }
            for effective, claim in effective_claims.items()
            if effective in error_ids
        ],
        "quote_errors": quote_errors,
        "contexts": {key: value for key, value in context_map.items()},
    }
    system_prompt = (
        "你是 RAG Judge 的 evidence patch 修复器（v1.2.5）。"
        "只输出 JSON 对象，结构必须严格为以下二选一："
        '1) {"fixes":[{"claim_id":"cl2","evidence_refs":'
        '[{"context_id":"C1","quote":"context 连续原文"}]}]}；'
        '2) {"refusal":{"claim_ids":["cl2"],"reason_code":"no_direct_quote",'
        '"reason":"..."}}。'
        "unsupported / insufficient_evidence 可以返回 evidence_refs: []；"
        "supported 必须非空；找不到直接 quote 时返回 refusal，不得返回 null。"
        "示例仅示意 JSON 结构；claim_id、support_status、quote 必须以本次输入为准，"
        "不得照抄示例。"
        f"示例：{self._patch_example_v125()}"
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(patch_payload, ensure_ascii=False)},
    ]
    response = await llm.chat(
        messages,
        temperature=0.0,
        response_format={"type": "json_object"},
    )
    if usage_collector is not None:
        usage_collector.append(response.usage)
    try:
        patch = EvidencePatchV125.model_validate_json(extract_json_text(response.content))
    except Exception as exc:  # noqa: BLE001
        self._patch_error(
            "patch_schema_invalid",
            "v1.2.5 evidence patch schema is invalid",
            content=str(response.content),
            details=str(exc),
        )
        raise AssertionError("unreachable") from exc

    claim_by_id = {
        str(getattr(claim, "claim_id", None) or f"cl{index}"): claim
        for index, claim in enumerate(initial.claims, 1)
    }

    if patch.refusal is not None:
        refusal = patch.refusal
        provided = [str(item) for item in refusal.claim_ids]
        self.contract_report["patch_refusal"] = refusal.model_dump(mode="json")
        self.contract_report["patch_provided_claims"] = provided
        missing = sorted(error_ids - set(provided))
        self.contract_report["patch_missing_claims"] = missing
        if missing:
            self._patch_error(
                "patch_refusal_incomplete",
                "refusal does not cover all quote error claims",
                content=str(response.content),
                details={"missing": missing, "expected": sorted(error_ids)},
            )
        extra = sorted(set(provided) - error_ids)
        if extra or len(set(provided)) != len(provided):
            self._patch_error(
                "patch_refusal_invalid",
                "refusal contains unknown or duplicate claim ids",
                content=str(response.content),
                details={"extra": extra, "provided": provided},
            )
        self._patch_error(
            "patch_refused",
            "v1.2.5 evidence patch refused",
            content=str(response.content),
            details=refusal.model_dump(mode="json"),
        )

    provided = [str(fix.claim_id) for fix in patch.fixes]
    self.contract_report["patch_provided_claims"] = provided
    missing = sorted(error_ids - set(provided))
    self.contract_report["patch_missing_claims"] = missing
    if missing:
        self._patch_error(
            "patch_incomplete",
            "fixes do not cover all quote error claims",
            content=str(response.content),
            details={"missing": missing, "expected": sorted(error_ids)},
        )
    extra = sorted(set(provided) - error_ids)
    if extra or len(set(provided)) != len(provided):
        self._patch_error(
            "patch_incomplete",
            "fixes contain unknown or duplicate claim ids",
            content=str(response.content),
            details={"extra": extra, "provided": provided},
        )

    seen: set[str] = set()
    unsupported_quote_claims: list[str] = []
    for fix in patch.fixes:
        if fix.claim_id not in claim_by_id:
            self._patch_error(
                "patch_incomplete",
                f"patch claim_id not allowed: {fix.claim_id}",
            )
        original = claim_by_id[fix.claim_id]
        status = getattr(original, "support_status", None)
        refs = list(fix.evidence_refs)
        if not refs:
            if status == "supported":
                self._patch_error(
                    "patch_empty_refs_for_supported",
                    f"supported claim {fix.claim_id} requires evidence_refs",
                    content=str(response.content),
                )
        else:
            if status == "insufficient_evidence":
                self._patch_error(
                    "patch_refs_for_insufficient",
                    f"insufficient_evidence claim {fix.claim_id} must not have " "evidence_refs",
                    content=str(response.content),
                )
            checks = [
                check_quote(
                    quote=ref.quote,
                    context_id=ref.context_id,
                    context_map=context_map,
                    claim_id=fix.claim_id,
                )
                for ref in refs
            ]
            bad = [check for check in checks if not check.ok]
            if bad:
                self._patch_error(
                    "patch_quote_invalid",
                    "patch quote invalid",
                    content=str(response.content),
                    details=[
                        {
                            "claim_id": check.claim_id,
                            "context_id": check.context_id,
                            "error": check.error,
                            "quote": (check.quote or "")[:300],
                        }
                        for check in bad
                    ],
                )
            if getattr(original, "claim_subtype", None) == "conflict" and status == "supported":
                quotes = {ref.quote.strip() for ref in refs}
                if len(quotes) < 2 or any(
                    left != right and (left in right or right in left)
                    for left in quotes
                    for right in quotes
                ):
                    self._patch_error(
                        "patch_conflict_refs_invalid",
                        f"conflict claim {fix.claim_id} needs >=2 distinct " "non-nested quotes",
                        content=str(response.content),
                    )
            if status == "unsupported":
                unsupported_quote_claims.append(fix.claim_id)
        seen.add(fix.claim_id)

    data = initial.model_dump(mode="json")
    by_effective = {
        str(claim.get("claim_id") or f"cl{index}"): index
        for index, claim in enumerate(data.get("claims") or [], 1)
    }
    for fix in patch.fixes:
        index = by_effective[fix.claim_id]
        data["claims"][index - 1]["evidence_refs"] = [
            ref.model_dump(mode="json") for ref in fix.evidence_refs
        ]
    merged = schema.model_validate(data)
    self.contract_report["repair_triggered"] = True
    self.contract_report["repair_count"] = 1
    self.contract_report["patch_applied_claims"] = sorted(seen)
    self.contract_report["patch_semantic_review_required"] = True
    self.contract_report["patch_unsupported_quote_claims"] = sorted(set(unsupported_quote_claims))
    return merged


__all__ = ["apply_evidence_patch", "apply_evidence_patch_v125", "patch_error"]
