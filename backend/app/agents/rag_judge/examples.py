"""RAG Judge 修复轮 JSON 示例构造（拆分自 rag_judge_agent，P2-6）。"""
from __future__ import annotations

import json
from typing import Any

from app.agents.rag_judge.prompts import (
    CONTRACT_REPAIR_VERSION,
    PATCH_EXAMPLE_CONTEXT,
)
from app.schemas.agents.rag_judge import JUDGE_SCHEMA_V2, JUDGE_SCHEMA_V3


def patch_example_v125(self: Any) -> str:
    return json.dumps(
        {
            "fixes": [
                {
                    "claim_id": "cl2",
                    "evidence_refs": [
                        {
                            "context_id": "C1",
                            "quote": PATCH_EXAMPLE_CONTEXT,
                        }
                    ],
                },
                {
                    "claim_id": "cl3",
                    "evidence_refs": [],
                },
            ]
        },
        ensure_ascii=False,
    )


def patch_example(self: Any) -> str:
    return json.dumps(
        {
            "fixes": [
                {
                    "claim_id": "cl2",
                    "evidence_refs": [
                        {
                            "context_id": "C1",
                            "quote": PATCH_EXAMPLE_CONTEXT,
                        }
                    ],
                }
            ]
        },
        ensure_ascii=False,
    )


def repair_example(self: Any) -> str | None:
    """给修复轮一条完整合法 JSON，避免长 schema 导致半截输出。"""
    if self.metric == "faithfulness":
        if self.prompt_version == CONTRACT_REPAIR_VERSION:
            # v1.2.3-only repair example: complete context quote + legal absence.
            # Must not contain Q23/生鲜食品/fixture-specific sentences.
            return json.dumps(
                {
                    "claims": [
                        {
                            "claim_id": "cl1",
                            "claim": "商品在签收后 24 小时内出现质量问题的，需提交照片反馈",
                            "claim_type": "factual_claim",
                            "claim_subtype": "policy",
                            "support_status": "supported",
                            "is_contradictory": False,
                            "contradiction_with": [],
                            "evidence_refs": [
                                {
                                    "context_id": "C1",
                                    "quote": ("商品在签收后 24 小时内出现质量问题的，" "需提交照片反馈。"),
                                }
                            ],
                            "reason": "quote 从 context 完整连续复制；answer 的截断句不是证据",
                        },
                        {
                            "claim_id": "cl2",
                            "claim": "文档未说明超时后的申诉渠道",
                            "claim_type": "non_factual",
                            "claim_subtype": "absence",
                            "support_status": None,
                            "is_contradictory": False,
                            "contradiction_with": [],
                            "evidence_refs": [],
                            "reason": "absence 不需要证据",
                        },
                    ],
                    "reason": "",
                },
                ensure_ascii=False,
            )
        if self.prompt_version == "v1.2.2":
            # v1.2.2-only repair example: legal non_factual absence.
            # Do not change v1.2.0/v1.2.1 examples below.
            return json.dumps(
                {
                    "claims": [
                        {
                            "claim_id": "cl1",
                            "claim": "订单签收后 7 天内可申请无理由退款",
                            "claim_type": "factual_claim",
                            "claim_subtype": "policy",
                            "support_status": "supported",
                            "is_contradictory": False,
                            "contradiction_with": [],
                            "evidence_refs": [
                                {
                                    "context_id": "C1",
                                    "quote": "订单签收后 7 天内可申请无理由退款。",
                                }
                            ],
                            "reason": "C1 原文",
                        },
                        {
                            "claim_id": "cl2",
                            "claim": "文档未提及超时后的申诉渠道",
                            "claim_type": "non_factual",
                            "claim_subtype": "absence",
                            "support_status": None,
                            "is_contradictory": False,
                            "contradiction_with": [],
                            "evidence_refs": [],
                            "reason": "absence 不需要证据",
                        },
                    ],
                    "reason": "",
                },
                ensure_ascii=False,
            )
        if self.schema_version in (JUDGE_SCHEMA_V2, JUDGE_SCHEMA_V3):
            return json.dumps(
                {
                    "claims": [
                        {
                            "claim_id": "cl1",
                            "claim": "订单签收后 7 天内可申请无理由退款",
                            "claim_type": "factual_claim",
                            "claim_subtype": "policy",
                            "support_status": "supported",
                            "is_contradictory": False,
                            "contradiction_with": [],
                            "evidence_refs": [
                                {
                                    "context_id": "C1",
                                    "quote": "订单签收后 7 天内可申请无理由退款。",
                                }
                            ],
                            "reason": "C1 原文",
                        }
                    ],
                    "reason": "",
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "claims": [
                    {
                        "claim": "订单签收后 7 天内可申请无理由退款",
                        "supported": True,
                        "evidence": ["订单签收后 7 天内可申请无理由退款。"],
                        "reason": "C1 原文",
                    }
                ],
                "reason": "",
            },
            ensure_ascii=False,
        )
    if self.metric == "answer_correctness":
        return json.dumps(
            {
                "score": 0.8,
                "missing_points": [],
                "wrong_facts": [],
                "reason": "关键事实正确",
            },
            ensure_ascii=False,
        )
    return json.dumps(
        {"score": 0.9, "reason": "直接回答了问题"},
        ensure_ascii=False,
    )


# ------------------------------------------------------------------ 便捷入口


__all__ = ["patch_example", "patch_example_v125", "repair_example"]
