"""RAG 批量评测 Schemas（Phase 3C）。"""
from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from app.schemas.base import BaseSchema
from app.schemas.rag import RagContextRead

ExecutionMode = Literal["retrieve", "query"]
PrecisionMode = Literal["at_k", "ap"]
EvidenceMatchMode = Literal["exact", "substring", "token_f1"]
RetryScope = Literal["all", "failed_only"]
RetrievalMode = Literal["hybrid", "vector", "keyword"]
SynthesisMode = Literal["extractive", "llm"]
PromptTemplate = Literal["strict_grounded", "concise_cs", "custom"]
CaseVerdict = Literal["pending", "pass", "fail"]
CaseRootCause = Literal[
    "retrieval_miss",
    "ranking_low",
    "hallucination",
    "kb_gap",
    "judge_error",
    "other",
]
CaseSymptomTag = Literal[
    "fact_error_or_fabrication",
    "missing_condition",
    "missed_abstention",
    "false_abstention",
    "off_topic",
    "self_contradiction",
    "policy_violation",
]
BadcaseScope = Literal["gate_failed", "review_failed", "both"]
CalibrationMetricName = Literal["answer_correctness", "faithfulness", "answer_relevancy"]

RETRIEVAL_METRICS: tuple[str, ...] = (
    "hit_rate",
    "mrr",
    "context_recall",
    "context_precision_at_k",
    "context_precision_ap_at_k",
)
JUDGE_METRICS: tuple[str, ...] = (
    "faithfulness",
    "answer_correctness",
    "answer_relevancy",
)
DETERMINISTIC_METRICS: tuple[str, ...] = ("assertion_pass",)
ALL_METRICS: frozenset[str] = frozenset(
    (*RETRIEVAL_METRICS, *JUDGE_METRICS, *DETERMINISTIC_METRICS)
)
DEFAULT_THRESHOLDS: dict[str, float] = {
    "faithfulness": 0.85,
    "answer_correctness": 0.80,
    "answer_relevancy": 0.80,
    "assertion_pass": 1.0,
    "hit_rate": 0.85,
    "mrr": 0.70,
    "context_recall": 0.80,
    "context_precision_at_k": 0.70,
    "context_precision_ap_at_k": 0.70,
}
DEFAULT_RETRIEVAL_METRICS: tuple[str, ...] = (
    "hit_rate",
    "mrr",
    "context_recall",
    "context_precision_at_k",
)
MAX_ITEMS = 200


def _normalize_retrieval_metrics(
    metrics: list[str] | None, *, precision_mode: PrecisionMode
) -> list[str]:
    chosen = list(metrics or DEFAULT_RETRIEVAL_METRICS)
    unknown = [item for item in chosen if item not in RETRIEVAL_METRICS]
    if unknown:
        raise ValueError(f"未知检索指标: {unknown}")
    if "context_precision_at_k" in chosen and "context_precision_ap_at_k" in chosen:
        raise ValueError("context_precision_at_k 与 context_precision_ap_at_k 只能选一个")
    expected_precision = (
        "context_precision_ap_at_k" if precision_mode == "ap" else "context_precision_at_k"
    )
    chosen = [item for item in chosen if not item.startswith("context_precision")]
    chosen.append(expected_precision)
    return chosen


class RagAssertionRules(BaseSchema):
    """零方差规则断言配置（可用于单题或 Run 级全局护栏）。"""

    must_contain_all: list[str] = Field(default_factory=list, max_length=30)
    must_contain_any: list[str] = Field(default_factory=list, max_length=30)
    must_not_contain: list[str] = Field(default_factory=list, max_length=30)
    regex_match: list[str] = Field(default_factory=list, max_length=20)
    max_latency_ms: int | None = Field(default=None, ge=1, le=300000)
    min_chars: int | None = Field(default=None, ge=0, le=50000)
    max_chars: int | None = Field(default=None, ge=1, le=50000)
    json_schema: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _validate_rules(self) -> RagAssertionRules:
        for attr in ("must_contain_all", "must_contain_any", "must_not_contain", "regex_match"):
            cleaned = [str(item).strip() for item in getattr(self, attr) if str(item).strip()]
            setattr(self, attr, cleaned)
        for pattern in self.regex_match:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"无效正则表达式 {pattern!r}: {exc}") from exc
        if (
            self.min_chars is not None
            and self.max_chars is not None
            and self.min_chars > self.max_chars
        ):
            raise ValueError("min_chars 不能大于 max_chars")
        return self

    def has_any_rule(self) -> bool:
        return bool(
            self.must_contain_all
            or self.must_contain_any
            or self.must_not_contain
            or self.regex_match
            or self.max_latency_ms is not None
            or self.min_chars is not None
            or self.max_chars is not None
            or bool(self.json_schema)
        )


class RagGatePolicy(BaseSchema):
    """CI/CD 回归门禁策略（绝对底线 + 相对基线容差带 + 退化题上限 + 健康度）。"""

    baseline_run_id: uuid.UUID | None = None
    absolute_floors: dict[str, float] = Field(default_factory=dict)
    max_relative_drop: dict[str, float] = Field(default_factory=dict)
    max_regressed_cases: int | None = Field(default=None, ge=0, le=MAX_ITEMS)
    max_invalid_rate: float | None = Field(default=0.05, ge=0.0, le=1.0)
    fail_on_partial: bool = True

    @model_validator(mode="after")
    def _validate_policy_maps(self) -> RagGatePolicy:
        for field_name in ("absolute_floors", "max_relative_drop"):
            raw_map = getattr(self, field_name)
            cleaned: dict[str, float] = {}
            for key, value in raw_map.items():
                if key not in ALL_METRICS:
                    raise ValueError(f"未知门禁指标: {key}")
                score = float(value)
                if not 0.0 <= score <= 1.0:
                    raise ValueError(f"门禁参数需在 0.0–1.0 之间: {field_name}.{key}={score}")
                cleaned[key] = round(score, 4)
            setattr(self, field_name, cleaned)
        return self


class RagEvaluationCreate(BaseSchema):
    dataset_version_id: uuid.UUID
    execution_mode: ExecutionMode
    adapter: str = Field(default="mock", max_length=50)
    target_id: uuid.UUID | None = None
    datasource_id: uuid.UUID | None = None
    split: Literal["train", "valid", "test"] = "test"
    category: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=MAX_ITEMS, ge=1, le=MAX_ITEMS)
    top_k: int = Field(default=5, ge=1, le=50)
    precision_mode: PrecisionMode = "at_k"
    evidence_match_mode: EvidenceMatchMode = "exact"
    retrieval_mode: RetrievalMode = "hybrid"
    hybrid_alpha: float = Field(default=0.6, ge=0.0, le=1.0)
    score_threshold: float = Field(default=0.0, ge=0.0, le=1.0)
    synthesis_mode: SynthesisMode = "extractive"
    temperature: float = Field(default=0.1, ge=0.0, le=1.0)
    prompt_template: PromptTemplate = "strict_grounded"
    system_prompt: str | None = Field(default=None, max_length=2000)
    include_retrieval_metrics: bool = False
    metrics: list[str] | None = None
    judge_metrics: list[str] | None = None
    judge_prompt_version: str | None = Field(default=None, max_length=20)
    use_judge_cache: bool = True
    run_assertions: RagAssertionRules | None = None
    thresholds: dict[str, float] | None = None
    item_ids: list[uuid.UUID] | None = None

    @model_validator(mode="after")
    def _validate_metrics(self) -> RagEvaluationCreate:
        if self.category is not None:
            self.category = self.category.strip() or None
        if self.system_prompt is not None:
            self.system_prompt = self.system_prompt.strip() or None
        if self.adapter == "http_target":
            if self.target_id is None:
                raise ValueError("http_target 适配器必须指定 target_id")
            if self.execution_mode != "query":
                raise ValueError("http_target 适配器目前仅支持 query 模式")
        if (
            self.synthesis_mode == "llm"
            and self.prompt_template == "custom"
            and not self.system_prompt
        ):
            raise ValueError("custom 模板必须提供 system_prompt")
        if self.thresholds is not None:
            cleaned_thresholds: dict[str, float] = {}
            for key, value in self.thresholds.items():
                if key not in ALL_METRICS:
                    raise ValueError(f"未知门禁指标: {key}")
                score = float(value)
                if not 0.0 <= score <= 1.0:
                    raise ValueError(f"门禁阈值需在 0.0–1.0 之间: {key}={score}")
                cleaned_thresholds[key] = round(score, 4)
            self.thresholds = cleaned_thresholds

        if self.execution_mode == "retrieve":
            if self.judge_metrics:
                raise ValueError("retrieve 模式不能包含 judge_metrics")
            self.metrics = _normalize_retrieval_metrics(
                self.metrics, precision_mode=self.precision_mode
            )
            return self

        if self.metrics and not self.include_retrieval_metrics:
            raise ValueError("query 模式未启用 include_retrieval_metrics 时不能包含检索指标")
        if self.include_retrieval_metrics:
            self.metrics = _normalize_retrieval_metrics(
                self.metrics, precision_mode=self.precision_mode
            )

        if self.judge_metrics is None:
            chosen_judge = list(JUDGE_METRICS)
        else:
            chosen_judge = list(self.judge_metrics)
        unknown_judge = [item for item in chosen_judge if item not in JUDGE_METRICS]
        if unknown_judge:
            raise ValueError(f"未知 Judge 指标: {unknown_judge}")
        self.judge_metrics = chosen_judge
        return self


class RagGateCreateRequest(RagEvaluationCreate):
    """CI/CD 回归门禁触发请求（202 异步入队）。"""

    gate_policy: RagGatePolicy = Field(default_factory=RagGatePolicy)


class RagEvaluationCreated(BaseSchema):
    run_id: uuid.UUID
    task_id: uuid.UUID
    status: str


class RagGateCreatedResponse(RagEvaluationCreated):
    baseline_run_id: uuid.UUID | None = None


class RagGateMetricItem(BaseSchema):
    metric: str
    baseline: float | None = None
    candidate: float | None = None
    delta: float | None = None
    floor: float | None = None
    max_drop: float | None = None
    passed: bool


class RagGateRegressedCase(BaseSchema):
    dataset_item_id: str
    item_key: str = ""
    query: str = ""
    metric: str | None = None
    baseline_score: float | None = None
    candidate_score: float | None = None
    detail_url: str = ""


class RagGateReportResponse(BaseSchema):
    run_id: str
    baseline_run_id: str | None = None
    dataset_name: str
    status: str
    verdict: Literal["pass", "fail", "pending"]
    exit_code: int
    reasons: list[str] = Field(default_factory=list)
    metrics: list[RagGateMetricItem] = Field(default_factory=list)
    regressed_cases: list[RagGateRegressedCase] = Field(default_factory=list)
    cache_stats: dict[str, Any] = Field(default_factory=dict)
    markdown_summary: str


class RagEvaluationResultRead(BaseSchema):
    id: uuid.UUID
    run_id: uuid.UUID
    dataset_item_id: uuid.UUID
    trace_id: uuid.UUID | None
    metric_name: str
    metric_version: str
    status: str
    invalid_reason: str | None
    derived_from_result_id: uuid.UUID | None
    score: float | None
    skipped_reason: str | None
    details: dict[str, Any]
    judge_config: dict[str, Any]
    raw_output: str | None
    raw_truncated: bool
    latency_ms: int | None
    error_message: str | None
    created_at: datetime


class RagEvaluationRunRead(BaseSchema):
    id: uuid.UUID
    task_id: uuid.UUID | None
    task_status: str | None = None
    task_progress: int | None = None
    parent_run_id: uuid.UUID | None
    attempt: int
    retry_scope: str
    dataset_id: uuid.UUID | None
    dataset_name: str
    dataset_version_id: uuid.UUID
    dataset_checksum: str | None
    execution_mode: str
    adapter: str
    target_id: uuid.UUID | None = None
    retrieval_config: dict[str, Any]
    judge_config: dict[str, Any]
    config_snapshot: dict[str, Any]
    item_selection: dict[str, Any]
    total_items: int
    completed_items: int
    skipped_items: int
    failed_items: int
    evaluated_items: int
    invalid_items: int
    unprocessed_items: int
    status: str
    aggregate: dict[str, Any] | None
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class RagEvaluationRunListItem(BaseSchema):
    id: uuid.UUID
    task_id: uuid.UUID | None
    task_status: str | None = None
    parent_run_id: uuid.UUID | None
    attempt: int
    dataset_name: str
    dataset_version_id: uuid.UUID
    execution_mode: str
    adapter: str
    target_id: uuid.UUID | None = None
    selection_mode: str = "all"
    total_items: int
    completed_items: int
    skipped_items: int
    failed_items: int
    evaluated_items: int
    invalid_items: int
    unprocessed_items: int
    status: str
    aggregate: dict[str, Any] | None = None
    error_message: str | None
    created_at: datetime
    completed_at: datetime | None


class MetricAggregate(BaseSchema):
    metric_name: str
    metric_version: str
    mean: float | None
    evaluated: int
    skipped: int
    invalid: int = 0
    failed: int
    coverage: float
    insufficient_count: int = 0
    insufficient_ratio: float | None = None
    all_insufficient_count: int = 0
    skip_reasons: dict[str, int] = Field(default_factory=dict)


class EvaluationSummaryGroup(BaseSchema):
    dataset_id: uuid.UUID | None
    dataset_name: str
    source_type: str
    execution_mode: str
    adapter: str
    run_count: int
    total_items: int
    metrics: list[MetricAggregate]


class RagEvaluationSummary(BaseSchema):
    groups: list[EvaluationSummaryGroup]


class RagCaseReviewUpsert(BaseSchema):
    """单条 Case 人工复核与 Badcase 归因请求。"""

    verdict: CaseVerdict
    root_cause: CaseRootCause | None = None
    symptom_tag: CaseSymptomTag | None = None
    human_score: float | None = Field(default=None, ge=0.0, le=1.0)
    note: str | None = Field(default=None, max_length=2000)


class RagCaseReviewRead(BaseSchema):
    id: uuid.UUID
    run_id: uuid.UUID
    dataset_item_id: uuid.UUID
    verdict: CaseVerdict
    root_cause: CaseRootCause | None = None
    symptom_tag: CaseSymptomTag | None = None
    human_score: float | None = None
    note: str | None = None
    promoted_gap_id: uuid.UUID | None = None
    reviewed_by: uuid.UUID | None = None
    reviewed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class RagCaseReviewSummary(BaseSchema):
    total_reviewed: int = 0
    passed: int = 0
    failed: int = 0
    pending: int = 0
    by_root_cause: dict[str, int] = Field(default_factory=dict)
    by_symptom_tag: dict[str, int] = Field(default_factory=dict)


class RagCaseReviewListResponse(BaseSchema):
    items: list[RagCaseReviewRead]
    summary: RagCaseReviewSummary


class RagPromoteGapRequest(BaseSchema):
    datasource_id: uuid.UUID | None = None
    priority: Literal["high", "medium", "low"] = "high"


class RagPromoteGapResponse(BaseSchema):
    gap_id: uuid.UUID
    datasource_id: uuid.UUID
    question: str
    review: RagCaseReviewRead


class RagBadcaseRerunRequest(BaseSchema):
    """Badcase 专项回归请求：支持按门禁/人工复核筛选并覆盖关键调参项。"""

    scope: BadcaseScope = "both"
    item_ids: list[uuid.UUID] | None = None
    top_k: int | None = Field(default=None, ge=1, le=50)
    retrieval_mode: RetrievalMode | None = None
    hybrid_alpha: float | None = Field(default=None, ge=0.0, le=1.0)
    score_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    synthesis_mode: SynthesisMode | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=1.0)
    prompt_template: PromptTemplate | None = None
    system_prompt: str | None = Field(default=None, max_length=2000)
    thresholds: dict[str, float] | None = None

    @model_validator(mode="after")
    def _validate_fields(self) -> RagBadcaseRerunRequest:
        if self.system_prompt is not None:
            self.system_prompt = self.system_prompt.strip() or None
        if self.thresholds is not None:
            cleaned: dict[str, float] = {}
            for key, value in self.thresholds.items():
                if key not in ALL_METRICS:
                    raise ValueError(f"未知门禁指标: {key}")
                score = float(value)
                if not 0.0 <= score <= 1.0:
                    raise ValueError(f"门禁阈值需在 0.0–1.0 之间: {key}={score}")
                cleaned[key] = round(score, 4)
            self.thresholds = cleaned
        return self


class RagEvaluationTrendPoint(BaseSchema):
    run_id: uuid.UUID
    created_at: datetime
    execution_mode: str
    adapter: str
    selection_mode: str
    total_items: int
    hit_rate: float | None = None
    mrr: float | None = None
    context_recall: float | None = None
    faithfulness: float | None = None
    answer_correctness: float | None = None
    answer_relevancy: float | None = None
    gate_pass_rate: float | None = None
    top_k: int | None = None
    retrieval_mode: str | None = None
    synthesis_mode: str | None = None
    prompt_template: str | None = None


class RagEvaluationTrendsResponse(BaseSchema):
    dataset_id: uuid.UUID
    include_subset_runs: bool
    items: list[RagEvaluationTrendPoint] = Field(default_factory=list)


class RagCalibrationScoreAlignment(BaseSchema):
    paired_count: int = 0
    aligned_metric: str | None = None
    mae: float | None = None
    mean_bias: float | None = None


class RagCalibrationResponse(BaseSchema):
    dataset_id: uuid.UUID | None = None
    days: int
    total_reviews: int = 0
    confirmed_reviews: int = 0
    verdict_counts: dict[str, int] = Field(default_factory=dict)
    root_cause_counts: dict[str, int] = Field(default_factory=dict)
    judge_error_rate: float | None = None
    score_alignment: RagCalibrationScoreAlignment


class ByoTraceItemInput(BaseSchema):
    """BYO-Traces 离线导入单条外部日志。"""

    item_key: str | None = Field(default=None, max_length=80)
    query: str | None = Field(default=None, max_length=10000)
    answer: str = Field(min_length=1, max_length=20000)
    retrieved_contexts: list[Any] = Field(default_factory=list, max_length=50)
    latency_ms: int | None = Field(default=None, ge=0, le=600000)
    model: str | None = Field(default=None, max_length=100)


class RagByoImportRequest(BaseSchema):
    """BYO-Traces 离线导入评测请求（支持黑盒无上下文或灰盒含上下文日志）。"""

    dataset_version_id: uuid.UUID
    traces: list[ByoTraceItemInput] = Field(min_length=1, max_length=MAX_ITEMS)
    include_retrieval_metrics: bool = False
    precision_mode: PrecisionMode = "at_k"
    evidence_match_mode: EvidenceMatchMode = "exact"
    top_k: int = Field(default=5, ge=1, le=50)
    metrics: list[str] | None = None
    judge_metrics: list[str] | None = None
    judge_prompt_version: str | None = Field(default=None, max_length=20)
    use_judge_cache: bool = True
    thresholds: dict[str, float] | None = None
    source_label: str | None = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def _validate_byo(self) -> RagByoImportRequest:
        if self.thresholds is not None:
            cleaned: dict[str, float] = {}
            for key, value in self.thresholds.items():
                if key not in ALL_METRICS:
                    raise ValueError(f"未知门禁指标: {key}")
                score = float(value)
                if not 0.0 <= score <= 1.0:
                    raise ValueError(f"门禁阈值需在 0.0–1.0 之间: {key}={score}")
                cleaned[key] = round(score, 4)
            self.thresholds = cleaned

        if self.metrics and not self.include_retrieval_metrics:
            raise ValueError("未启用 include_retrieval_metrics 时不能包含检索指标")
        if self.include_retrieval_metrics:
            self.metrics = _normalize_retrieval_metrics(
                self.metrics, precision_mode=self.precision_mode
            )

        if self.judge_metrics is not None:
            unknown = [m for m in self.judge_metrics if m not in JUDGE_METRICS]
            if unknown:
                raise ValueError(f"未知 Judge 指标: {unknown}")
        else:
            self.judge_metrics = list(JUDGE_METRICS)
        return self


class RagByoImportResponse(BaseSchema):
    run_id: uuid.UUID
    task_id: uuid.UUID
    status: str
    matched_items: int
    unmatched_count: int
    with_contexts_count: int
    detected_mode: Literal["blackbox", "graybox", "partial_graybox"]


class RagRemediationPlanResponse(BaseSchema):
    run_id: str
    dataset_name: str
    epistemic_boundary: dict[str, Any] = Field(default_factory=dict)
    summary: dict[str, Any] = Field(default_factory=dict)
    kb_content_fixes: list[dict[str, Any]] = Field(default_factory=list)
    prompt_and_abstention_fixes: list[dict[str, Any]] = Field(default_factory=list)
    retrieval_and_chunking_fixes: list[dict[str, Any]] = Field(default_factory=list)


class RagCompareResponse(BaseSchema):
    baseline_run_id: str
    candidate_run_id: str
    dataset_id: str
    summary: dict[str, Any] = Field(default_factory=dict)
    metric_deltas: dict[str, Any] = Field(default_factory=dict)
    probe_deltas: dict[str, Any] = Field(default_factory=dict)
    fixed: list[dict[str, Any]] = Field(default_factory=list)
    regressed: list[dict[str, Any]] = Field(default_factory=list)
    persistent_fail: list[dict[str, Any]] = Field(default_factory=list)
    stable_pass: list[dict[str, Any]] = Field(default_factory=list)


PlaygroundAdapter = Literal["knowledge_base", "http_target", "weknora", "mock"]
ExpectedBehavior = Literal["answer", "abstain"]


class RagPlaygroundEvidenceInput(BaseSchema):
    document_id: str | None = Field(default=None, max_length=200)
    chunk_id: str | None = Field(default=None, max_length=200)
    evidence_text: str = Field(min_length=1, max_length=8000)


class RagPlaygroundRequest(BaseSchema):
    """单题 Playground 即时重跑与调试请求。"""

    query: str = Field(min_length=1, max_length=4000)
    adapter: PlaygroundAdapter = "knowledge_base"
    target_id: uuid.UUID | None = None
    datasource_id: uuid.UUID | None = None
    execution_mode: ExecutionMode = "query"
    top_k: int = Field(default=5, ge=1, le=50)
    retrieval_mode: RetrievalMode = "hybrid"
    hybrid_alpha: float = Field(default=0.6, ge=0.0, le=1.0)
    score_threshold: float = Field(default=0.0, ge=0.0, le=1.0)
    synthesis_mode: SynthesisMode = "extractive"
    temperature: float = Field(default=0.1, ge=0.0, le=1.0)
    prompt_template: PromptTemplate = "strict_grounded"
    system_prompt: str | None = Field(default=None, max_length=2000)
    precision_mode: PrecisionMode = "at_k"
    evidence_match_mode: EvidenceMatchMode = "exact"
    include_retrieval_metrics: bool = True
    run_judge: bool = True
    judge_metrics: list[str] = Field(default_factory=lambda: list(JUDGE_METRICS))
    dataset_item_id: uuid.UUID | None = None
    gold_answer: str | None = Field(default=None, max_length=20000)
    gold_evidence: list[RagPlaygroundEvidenceInput] | None = None
    expected_behavior: ExpectedBehavior | None = None
    assertions: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _validate_playground(self) -> RagPlaygroundRequest:
        self.query = self.query.strip()
        if not self.query:
            raise ValueError("query 不能为空")
        if self.system_prompt is not None:
            self.system_prompt = self.system_prompt.strip() or None
        if self.gold_answer is not None:
            self.gold_answer = self.gold_answer.strip() or None
        if self.adapter == "http_target":
            if self.target_id is None:
                raise ValueError("http_target 适配器必须指定 target_id")
            if self.execution_mode != "query":
                raise ValueError("http_target 适配器目前仅支持 query 模式")
        if (
            self.execution_mode == "query"
            and self.adapter == "knowledge_base"
            and self.synthesis_mode == "llm"
            and self.prompt_template == "custom"
            and not self.system_prompt
        ):
            raise ValueError("custom 模板必须提供 system_prompt")
        unknown = [item for item in self.judge_metrics if item not in JUDGE_METRICS]
        if unknown:
            raise ValueError(f"未知 Judge 指标: {unknown}")
        return self


class RagPlaygroundMetricItem(BaseSchema):
    metric_name: str
    metric_version: str
    status: str
    score: float | None = None
    skipped_reason: str | None = None
    invalid_reason: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int | None = None
    error_message: str | None = None


class RagPlaygroundResponse(BaseSchema):
    trace_id: uuid.UUID
    dataset_item_id: uuid.UUID | None = None
    adapter: str
    execution_mode: ExecutionMode
    context_source: str
    context_available: bool
    execution_status: str
    error_message: str | None = None
    query: str
    answer: str | None = None
    retrieved_contexts: list[RagContextRead] = Field(default_factory=list)
    metrics: dict[str, RagPlaygroundMetricItem] = Field(default_factory=dict)
    epistemic_boundary: dict[str, Any] = Field(default_factory=dict)
    symptom_tag: str | None = None
    auto_root_cause: str | None = None
    latency_ms: int | None = None
    total_latency_ms: int = 0


__all__ = [
    "ALL_METRICS",
    "BadcaseScope",
    "ByoTraceItemInput",
    "CalibrationMetricName",
    "CaseRootCause",
    "CaseSymptomTag",
    "CaseVerdict",
    "DEFAULT_RETRIEVAL_METRICS",
    "DEFAULT_THRESHOLDS",
    "DETERMINISTIC_METRICS",
    "JUDGE_METRICS",
    "MAX_ITEMS",
    "RETRIEVAL_METRICS",
    "EvaluationSummaryGroup",
    "RagBadcaseRerunRequest",
    "RagByoImportRequest",
    "RagByoImportResponse",
    "RagCalibrationResponse",
    "RagCalibrationScoreAlignment",
    "RagCaseReviewListResponse",
    "RagCaseReviewRead",
    "RagCaseReviewSummary",
    "RagCaseReviewUpsert",
    "RagCompareResponse",
    "RagEvaluationCreated",
    "RagEvaluationTrendPoint",
    "RagEvaluationTrendsResponse",
    "MetricAggregate",
    "RagEvaluationCreate",
    "RagEvaluationResultRead",
    "RagEvaluationRunListItem",
    "RagEvaluationRunRead",
    "RagEvaluationSummary",
    "RagPlaygroundEvidenceInput",
    "RagPlaygroundMetricItem",
    "RagPlaygroundRequest",
    "RagPlaygroundResponse",
    "RagPromoteGapRequest",
    "RagPromoteGapResponse",
    "RagRemediationPlanResponse",
]
