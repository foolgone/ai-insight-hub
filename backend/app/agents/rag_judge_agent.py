"""RAG Judge Agent（Phase 3B；P2-6 已拆分辅助模块至 ``app.agents.rag_judge``）。"""
from __future__ import annotations

import hashlib
import json
import math
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import (
    AgentConfig,
    AgentInputError,
    AgentOutputError,
    AgentResult,
    BaseAgent,
)
from app.agents.rag_judge import examples as _examples
from app.agents.rag_judge import patch_repair as _patch_repair
from app.agents.rag_judge import validators as _validators
from app.agents.rag_judge.prompts import (
    CLAIM_DECOMPOSITION_VERSION,
    CONTRACT_REPAIR_VERSION,
    ContradictionContractError,
    PATCH_EXAMPLE_CONTEXT as PATCH_EXAMPLE_CONTEXT,
    PATCH_REPAIR_VERSION as PATCH_REPAIR_VERSION,
    PATCH_REPAIR_VERSIONS,
    PATCH_SCHEMA_PATH as PATCH_SCHEMA_PATH,
    PATCH_SCHEMA_PATHS,
    PATCH_SCHEMA_V125_PATH as PATCH_SCHEMA_V125_PATH,
    PROMPT_DIR,
    PROMPT_VERSION_PATTERN as PROMPT_VERSION_PATTERN,
    RagJudgePromptError,
    load_judge_prompt,
    load_prompt_manifest,
    resolve_prompt_version,
)
from app.agents.structured_output import StructuredOutputError, extract_json_text
from app.core.config import settings
from app.schemas.agents.rag_judge import (
    JUDGE_SCHEMA_V2,
    JUDGE_SCHEMA_V3,
    METRIC_OUTPUT_SCHEMAS,
    RagJudgeInput,
    RagJudgeMetric,
    judge_schema_version,
    metric_version_for_prompt,
    output_schema_for,
)
from app.schemas.agents.rag_judge_evidence import (
    QuoteCheck,
    QuoteContractError,
    quote_validator_sha256,
)


class RagJudgeAgent(BaseAgent):
    """按 metric 参数化的 Judge Agent。"""

    def __init__(
        self,
        metric: RagJudgeMetric,
        *,
        config: AgentConfig | None = None,
        llm: Any = None,
        credentials: Any = None,
        prompt_version: str | None = None,
    ) -> None:
        if metric not in METRIC_OUTPUT_SCHEMAS:
            raise ValueError(f"unsupported rag judge metric: {metric}")
        self.metric: RagJudgeMetric = metric
        self.prompt_version = resolve_prompt_version(prompt_version)
        manifest = load_prompt_manifest(self.prompt_version)
        expected_schema_version = judge_schema_version(self.prompt_version)
        manifest_schema_version = manifest.get("schema_version")
        if (
            manifest_schema_version is not None
            and manifest_schema_version != expected_schema_version
        ):
            raise RagJudgePromptError(
                "rag judge manifest schema_version mismatch: "
                f"{manifest_schema_version!r} != {expected_schema_version!r}"
            )
        self.schema_version = str(manifest_schema_version or expected_schema_version)
        self.rubric_version = str(manifest.get("rubric_version") or self.prompt_version)
        self.prompt_status = str(manifest.get("status") or "unknown")
        self.prompt_active = bool(manifest.get("active", False))
        self._active_input: RagJudgeInput | None = None
        self._contract_validation_attempts = 0
        self.contract_repair_version: str | None = None
        self.quote_validator_sha256: str | None = None
        self.contract_report: dict[str, Any] | None = None
        if self.prompt_version in (CONTRACT_REPAIR_VERSION, *PATCH_REPAIR_VERSIONS) and (
            metric == "faithfulness"
        ):
            self.contract_repair_version = self.prompt_version
            self.quote_validator_sha256 = quote_validator_sha256()
            self.contract_report = {
                "contract_version": self.prompt_version,
                "quote_validator_sha256": self.quote_validator_sha256,
                "quote_precheck_errors": [],
                "mixed_sentence_warnings": [],
                "repair_triggered": False,
                "repair_count": 0,
                "passed_after_repair": None,
                "final_errors": [],
            }
            if self.prompt_version in PATCH_REPAIR_VERSIONS:
                schema_path = PATCH_SCHEMA_PATHS[self.prompt_version]
                self.contract_report.update(
                    {
                        "patch_schema_sha256": hashlib.sha256(schema_path.read_bytes()).hexdigest(),
                        "patch_applied_claims": [],
                        "patch_semantic_review_required": False,
                    }
                )
            if self.prompt_version == CLAIM_DECOMPOSITION_VERSION:
                self.contract_report.update(
                    {
                        "patch_refusal": None,
                        "patch_unsupported_quote_claims": [],
                        "patch_expected_claims": [],
                        "patch_provided_claims": [],
                        "patch_missing_claims": [],
                    }
                )
        elif self.prompt_version in PATCH_REPAIR_VERSIONS and metric == "answer_correctness":
            self.contract_report = {
                "contract_version": self.prompt_version,
                "correctness_first_sentence_warning": None,
            }
        super().__init__(
            config
            or AgentConfig(
                name=f"rag_judge_{metric}",
                version=self.prompt_version,
                # Judge 输出含 claim 明细，推理模型还会占 reasoning token
                max_tokens=settings.RAG_JUDGE_MAX_TOKENS,
            ),
            llm=llm,
            credentials=credentials,
        )
        self.output_schema = output_schema_for(metric, self.schema_version)

    # ------------------------------------------------------------------ 元信息

    @property
    def metric_version(self) -> str:
        return metric_version_for_prompt(self.metric, self.prompt_version)

    @property
    def prompt_sha256(self) -> str:
        return hashlib.sha256(self._load_prompt().encode("utf-8")).hexdigest()

    # ------------------------------------------------------------------ BaseAgent hooks

    def _init_tools(self) -> None:
        self.tools = {}

    def _load_prompt(self) -> str:
        if self._prompt is None:
            self._prompt = load_judge_prompt(self.prompt_version, self.metric)
        return self._prompt

    def _create_agent(self, input_data: Any) -> list[dict[str, str]]:
        payload = RagJudgeInput.model_validate(dict(input_data))
        self._active_input = payload

        user_payload: dict[str, Any] = {"query": payload.query}
        if self.metric == "faithfulness":
            user_payload["answer"] = payload.answer
            if self.schema_version in (JUDGE_SCHEMA_V2, JUDGE_SCHEMA_V3):
                # 显式给 context_id，避免模型把文档章节号（如 ## 7）当成 C7。
                user_payload["contexts"] = payload.contexts
                user_payload["context_ids"] = [
                    f"C{index}" for index in range(1, len(payload.contexts) + 1)
                ]
            else:
                user_payload["contexts"] = payload.contexts
        elif self.metric == "answer_correctness":
            user_payload["answer"] = payload.answer
            user_payload["gold_answer"] = payload.gold_answer
        else:
            user_payload["answer"] = payload.answer

        return [
            {"role": "system", "content": self._load_prompt()},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ]

    def _validate_input(self, input_data: Any) -> None:
        try:
            payload = RagJudgeInput.model_validate(dict(input_data))
        except Exception as exc:  # noqa: BLE001 - 统一转输入错误
            raise AgentInputError(f"invalid rag judge input: {exc}") from exc

        answer = (payload.answer or "").strip()
        if self.metric == "faithfulness":
            if not answer:
                raise AgentInputError("answer is required for faithfulness")
            if not payload.contexts:
                raise AgentInputError("contexts are required for faithfulness")
        elif self.metric == "answer_correctness":
            if not answer:
                raise AgentInputError("answer is required for answer_correctness")
            if not (payload.gold_answer or "").strip():
                raise AgentInputError("gold_answer is required for answer_correctness")
        else:
            if not answer:
                raise AgentInputError("answer is required for answer_relevancy")

    def _validate_output(self, data: Any) -> dict[str, Any]:
        schema = self.output_schema
        if schema is None:
            raise AgentOutputError("rag judge output schema is not configured")
        if isinstance(data, schema):
            parsed = data
        else:
            try:
                parsed = schema.model_validate(data)
            except Exception as exc:  # noqa: BLE001
                raise AgentOutputError(f"invalid rag judge output: {exc}") from exc
        return parsed.model_dump(mode="json")

    def _validate_parsed(self, model: Any) -> None:
        """业务校验：分数合法；v1.2.3+ 额外做 evidence quote 合同预校验。"""
        if self.metric == "faithfulness" and self.contract_report is not None:
            if self.prompt_version == CLAIM_DECOMPOSITION_VERSION:
                self._validate_contradiction_references(model)
            self._validate_quote_contract(model)
        elif self.prompt_version in PATCH_REPAIR_VERSIONS and self.metric == "answer_correctness":
            self._check_correctness_first_sentence(model)

        score = getattr(model, "score", None)
        if score is None:
            return
        value = float(score)
        if not math.isfinite(value) or value < 0 or value > 1:
            raise ValueError("score must be a finite number within [0, 1]")

    def _validate_contradiction_references(self, model: Any) -> None:
        _validators.validate_contradiction_references(self, model)

    def _check_correctness_first_sentence(self, model: Any) -> None:
        _validators.check_correctness_first_sentence(self, model)

    def _validate_quote_contract(self, model: Any) -> None:
        _validators.validate_quote_contract(self, model)

    @staticmethod
    def _quote_check_payload(check: QuoteCheck, code: str) -> dict[str, Any]:
        return _validators.quote_check_payload(check, code)

    async def _parse_structured_output(
        self,
        schema: Any,
        *,
        text: str,
        llm: Any,
        usage_collector: list[Any] | None = None,
        validator: Any = None,
        raw_sink: list[str] | None = None,
        repair_example: str | None = None,
        model_name: str | None = None,
        retry_config: Any | None = None,
    ) -> Any:
        """v1.2.4/v1.2.5: initial schema single-pass + evidence-only patch."""
        if self.metric != "faithfulness" or self.prompt_version not in PATCH_REPAIR_VERSIONS:
            return await super()._parse_structured_output(
                schema,
                text=text,
                llm=llm,
                usage_collector=usage_collector,
                validator=validator,
                raw_sink=raw_sink,
                repair_example=repair_example,
                model_name=model_name,
                retry_config=retry_config,
            )
        try:
            initial = schema.model_validate_json(extract_json_text(text))
        except Exception as exc:  # noqa: BLE001
            self._record_final_error("initial_schema_invalid", exc)
            raise StructuredOutputError(
                "initial faithfulness output is schema-invalid",
                original_output=text,
                raw_output=text,
                validation_errors=str(exc),
            ) from exc

        try:
            self._validate_parsed(initial)
        except QuoteContractError as exc:
            quote_errors = [
                item
                for item in (self.contract_report or {}).get("quote_precheck_errors", [])
                if item.get("code") in {"quote_not_found", "unknown_context_id", "empty_quote"}
            ]
            if not quote_errors:
                self._record_final_error("mixed_sentence_requires_review", exc)
                raise StructuredOutputError(
                    "mixed sentence requires review; evidence patch cannot split claims",
                    original_output=text,
                    raw_output=text,
                    validation_errors=str(exc),
                ) from exc
            try:
                if self.prompt_version == CLAIM_DECOMPOSITION_VERSION:
                    merged = await self._apply_evidence_patch_v125(
                        initial,
                        schema=schema,
                        quote_errors=quote_errors,
                        llm=llm,
                        usage_collector=usage_collector,
                    )
                else:
                    merged = await self._apply_evidence_patch(
                        initial,
                        schema=schema,
                        quote_errors=quote_errors,
                        llm=llm,
                        usage_collector=usage_collector,
                    )
                try:
                    self._validate_parsed(merged)
                except ContradictionContractError as exc:
                    self._record_final_error("contradiction_reference_invalid", exc)
                    raise StructuredOutputError(
                        "contradiction reference invalid after patch",
                        original_output=text,
                        raw_output=text,
                        validation_errors=str(exc),
                    ) from exc
            except StructuredOutputError:
                raise
            except ContradictionContractError as exc:
                self._record_final_error("contradiction_reference_invalid", exc)
                raise StructuredOutputError(
                    "contradiction reference invalid",
                    original_output=text,
                    raw_output=text,
                    validation_errors=str(exc),
                ) from exc
            except Exception as exc:  # noqa: BLE001
                self._record_final_error("patch_failed", exc)
                raise StructuredOutputError(
                    "evidence patch failed",
                    original_output=text,
                    raw_output=text,
                    validation_errors=str(exc),
                ) from exc
            if raw_sink is not None:
                raw_sink.append(json.dumps(merged.model_dump(mode="json"), ensure_ascii=False))
            return merged
        except ContradictionContractError as exc:
            self._record_final_error("contradiction_reference_invalid", exc)
            raise StructuredOutputError(
                "contradiction reference invalid",
                original_output=text,
                raw_output=text,
                validation_errors=str(exc),
            ) from exc

        if raw_sink is not None:
            raw_sink.append(text)
        return initial

    async def _apply_evidence_patch(
        self,
        initial: Any,
        *,
        schema: Any,
        quote_errors: list[dict[str, Any]],
        llm: Any,
        usage_collector: list[Any] | None,
    ) -> Any:
        return await _patch_repair.apply_evidence_patch(
            self,
            initial,
            schema=schema,
            quote_errors=quote_errors,
            llm=llm,
            usage_collector=usage_collector,
        )

    def _patch_error(
        self,
        code: str,
        message: str,
        *,
        content: str | None = None,
        details: Any = None,
    ) -> None:
        _patch_repair.patch_error(self, code, message, content=content, details=details)

    async def _apply_evidence_patch_v125(
        self,
        initial: Any,
        *,
        schema: Any,
        quote_errors: list[dict[str, Any]],
        llm: Any,
        usage_collector: list[Any] | None,
    ) -> Any:
        return await _patch_repair.apply_evidence_patch_v125(
            self,
            initial,
            schema=schema,
            quote_errors=quote_errors,
            llm=llm,
            usage_collector=usage_collector,
        )

    def _patch_example_v125(self) -> str:
        return _examples.patch_example_v125(self)

    def _patch_example(self) -> str:
        return _examples.patch_example(self)

    def _record_final_error(self, code: str, exc: Exception) -> None:
        if self.contract_report is None:
            return
        validation_errors = getattr(exc, "validation_errors", None) or str(exc)
        self.contract_report["final_errors"] = [
            {
                "code": code,
                "error_type": type(exc).__name__,
                "validation_errors": validation_errors,
            }
        ]
        self.contract_report["passed_after_repair"] = False

    def _repair_example(self) -> str | None:
        return _examples.repair_example(self)

    async def judge(
        self,
        input_data: Any,
        *,
        session: AsyncSession | None = None,
        task_id: uuid.UUID | str | None = None,
        scope: str | None = None,
        user_id: uuid.UUID | None = None,
        datasource_id: uuid.UUID | None = None,
    ) -> AgentResult:
        """执行一次 Judge（等价于 ``invoke``）。"""
        return await self.invoke(
            input_data,
            session=session,
            task_id=task_id,
            scope=scope,
            user_id=user_id,
            datasource_id=datasource_id,
        )


__all__ = [
    "CLAIM_DECOMPOSITION_VERSION",
    "CONTRACT_REPAIR_VERSION",
    "ContradictionContractError",
    "PATCH_EXAMPLE_CONTEXT",
    "PATCH_REPAIR_VERSION",
    "PATCH_REPAIR_VERSIONS",
    "PATCH_SCHEMA_PATH",
    "PATCH_SCHEMA_PATHS",
    "PATCH_SCHEMA_V125_PATH",
    "PROMPT_DIR",
    "PROMPT_VERSION_PATTERN",
    "RagJudgeAgent",
    "RagJudgePromptError",
    "load_judge_prompt",
    "load_prompt_manifest",
    "resolve_prompt_version",
]
