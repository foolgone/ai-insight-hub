"""RAG Judge 输出契约校验（引用/首句/矛盾引用，拆分自 rag_judge_agent，P2-6）。"""
from __future__ import annotations

import re
from typing import Any

from app.agents.rag_judge.prompts import ContradictionContractError
from app.schemas.agents.rag_judge_evidence import (
    QuoteCheck,
    QuoteContractError,
    build_context_map,
    check_claims_evidence,
    detect_mixed_absence,
    format_quote_contract_error,
)


def validate_contradiction_references(self: Any, model: Any) -> None:
    """v1.2.5: is_contradictory / contradiction_with reference integrity."""
    claims = list(getattr(model, "claims", None) or [])
    effective: dict[str, Any] = {}
    for index, claim in enumerate(claims, 1):
        claim_id = str(getattr(claim, "claim_id", None) or f"cl{index}")
        if claim_id in effective:
            raise ContradictionContractError(f"duplicate effective claim_id: {claim_id}")
        effective[claim_id] = claim

    for claim_id, claim in effective.items():
        flag = bool(getattr(claim, "is_contradictory", False))
        refs = [str(ref).strip() for ref in (getattr(claim, "contradiction_with", None) or [])]
        if flag and not refs:
            raise ContradictionContractError(
                f"{claim_id}: is_contradictory=true requires contradiction_with"
            )
        if not flag and refs:
            raise ContradictionContractError(
                f"{claim_id}: is_contradictory=false requires empty contradiction_with"
            )
        if len(set(refs)) != len(refs):
            raise ContradictionContractError(f"{claim_id}: duplicate contradiction_with ids")
        for ref in refs:
            if not ref:
                raise ContradictionContractError(f"{claim_id}: empty contradiction_with id")
            if ref == claim_id:
                raise ContradictionContractError(
                    f"{claim_id}: contradiction_with cannot reference itself"
                )
            if ref not in effective:
                raise ContradictionContractError(
                    f"{claim_id}: contradiction_with unknown claim_id {ref!r}"
                )


def check_correctness_first_sentence(self: Any, model: Any) -> None:
    """v1.2.4 warning only: first-sentence wrong_facts with score > 0.2."""
    if self.contract_report is None or self._active_input is None:
        return
    score = getattr(model, "score", None)
    wrong_facts = list(getattr(model, "wrong_facts", None) or [])
    answer = (self._active_input.answer or "").strip()
    if score is None or not answer or not wrong_facts:
        return
    first_sentence = re.split(r"[。！？\n]", answer, maxsplit=1)[0].strip()
    normalized_first = "".join(first_sentence.split())
    for wrong in wrong_facts:
        normalized_wrong = "".join(str(wrong).split())
        if normalized_first and (
            normalized_first in normalized_wrong or normalized_wrong in normalized_first
        ):
            if float(score) > 0.2:
                self.contract_report["correctness_first_sentence_warning"] = {
                    "score": float(score),
                    "first_sentence": first_sentence,
                    "wrong_fact": str(wrong),
                }
            return


def validate_quote_contract(self: Any, model: Any) -> None:
    """v1.2.3-only：让 Agent 在 repair 前看到 quote 错误。"""
    assert self.contract_report is not None
    self._contract_validation_attempts += 1
    attempt = self._contract_validation_attempts
    claims = list(getattr(model, "claims", None) or [])

    contexts = list(self._active_input.contexts) if self._active_input else []
    context_map = build_context_map(contexts)
    if not context_map:
        self.contract_report["repair_triggered"] = True
        self.contract_report["repair_count"] = 1
        self.contract_report["final_errors"] = [
            {"code": "contexts_unavailable", "message": "contexts required for quote precheck"}
        ]
        raise QuoteContractError(
            "quote_contract_violation: contexts are unavailable; cannot verify "
            "evidence quotes. Provide contexts or do not mark evidence as supported."
        )
    checks = check_claims_evidence(claims, context_map)
    quote_errors = [check for check in checks if not check.ok]

    mixed_errors: list[dict[str, Any]] = []
    mixed_warnings: list[dict[str, Any]] = []
    for index, claim in enumerate(claims, 1):
        if getattr(claim, "claim_type", None) != "factual_claim":
            continue
        text = str(getattr(claim, "claim", "") or "")
        if not detect_mixed_absence(text):
            continue
        entry = {
            "claim_id": str(getattr(claim, "claim_id", None) or f"cl{index}"),
            "claim": text,
            "code": "mixed_sentence_factual_absence",
        }
        if getattr(claim, "support_status", None) == "supported":
            mixed_errors.append(entry)
        else:
            mixed_warnings.append(entry)

    self.contract_report["mixed_sentence_warnings"] = mixed_warnings[:5]
    if attempt == 1:
        self.contract_report["quote_precheck_errors"] = [
            self._quote_check_payload(check, "quote_contract") for check in quote_errors[:5]
        ] + mixed_errors[:5]
        if quote_errors or mixed_errors:
            self.contract_report["repair_triggered"] = True
            self.contract_report["repair_count"] = 1
    elif quote_errors or mixed_errors:
        self.contract_report["final_errors"] = [
            self._quote_check_payload(check, "quote_contract") for check in quote_errors[:5]
        ] + mixed_errors[:5]
        self.contract_report["passed_after_repair"] = False
    else:
        self.contract_report["passed_after_repair"] = True

    if not quote_errors and not mixed_errors:
        if attempt == 1:
            self.contract_report["passed_after_repair"] = True
        return

    message = format_quote_contract_error(quote_errors)
    if mixed_errors:
        mixed_lines = [
            f"- claim_id={entry['claim_id']} code=mixed_sentence_factual_absence "
            f"claim={entry['claim']!r}"
            for entry in mixed_errors[:5]
        ]
        message += (
            "\nmixed_sentence_violation: factual_claim must not contain an "
            "absence clause. Split it into one factual claim and one "
            "non_factual/absence claim (support_status=null, evidence_refs=[]).\n"
            + "\n".join(mixed_lines)
        )
    if len(message) > 2000:
        message = message[:1999] + "…"
    raise QuoteContractError(message)


def quote_check_payload(check: QuoteCheck, code: str) -> dict[str, Any]:
    return {
        "claim_id": check.claim_id,
        "context_id": check.context_id,
        "code": check.error or code,
        "quote": (check.quote or "")[:300],
        "context_excerpt": (check.context_excerpt or "")[:300] or None,
    }


__all__ = [
    "check_correctness_first_sentence",
    "quote_check_payload",
    "validate_contradiction_references",
    "validate_quote_contract",
]
