import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import * as ragApi from '../api/ragEvaluations'
import { pollIntervalWithRateLimit } from '../lib/polling'

export const ragEvaluationKeys = {
  all: ['rag-evaluations'],
  list: (params = {}) => ['rag-evaluations', 'list', params],
  trends: (params = {}) => ['rag-evaluations', 'trends', params],
  calibration: (params = {}) => ['rag-evaluations', 'calibration', params],
  compare: (baseId, targetId) => ['rag-evaluations', 'compare', baseId, targetId],
  remediationPlan: runId => ['rag-evaluations', 'remediation-plan', runId],
  detail: runId => ['rag-evaluations', 'detail', runId],
  results: (runId, params = {}) => ['rag-evaluations', 'results', runId, params],
  failures: (runId, params = {}) => ['rag-evaluations', 'failures', runId, params],
  reviews: runId => ['rag-evaluations', 'reviews', runId],
  trace: traceId => ['rag-traces', traceId],
  datasets: (params = {}) => ['qa-datasets', 'list', params],
  versions: datasetId => ['qa-datasets', 'versions', datasetId],
  preflight: (datasetId, versionId) => ['qa-datasets', 'preflight', datasetId, versionId],
  items: (datasetId, versionId, params = {}) => [
    'qa-datasets',
    'items',
    datasetId,
    versionId,
    params,
  ],
  item: (datasetId, versionId, itemId) => ['qa-datasets', 'item', datasetId, versionId, itemId],
}

const ACTIVE_STATUSES = new Set(['pending', 'queued', 'running'])

/** 评测 Run 列表；有 running/queued 时 5s 轮询，429 自动退避。 */
export function useRagEvaluationsQuery(params = {}, options = {}) {
  return useQuery({
    queryKey: ragEvaluationKeys.list(params),
    queryFn: () => ragApi.listRagEvaluations(params),
    refetchInterval: query =>
      pollIntervalWithRateLimit(5000, query, data =>
        (data?.items || []).some(item => ACTIVE_STATUSES.has(item.status))
      ),
    ...options,
  })
}

/** Run 详情；运行中轮询，429 自动退避。 */
export function useRagEvaluationQuery(runId, options = {}) {
  return useQuery({
    queryKey: ragEvaluationKeys.detail(runId),
    queryFn: () => ragApi.getRagEvaluation(runId),
    enabled: Boolean(runId),
    refetchInterval: query =>
      pollIntervalWithRateLimit(5000, query, data => ACTIVE_STATUSES.has(data?.status)),
    ...options,
  })
}

export function useRagEvaluationResultsQuery(runId, params = {}, options = {}) {
  return useQuery({
    queryKey: ragEvaluationKeys.results(runId, params),
    queryFn: () => ragApi.listRagEvaluationResults(runId, params),
    enabled: Boolean(runId),
    ...options,
  })
}

export function useAllRagEvaluationResultsQuery(runId, { maxRows = 1000 } = {}, options = {}) {
  return useQuery({
    queryKey: ['rag-evaluations', 'all-results', runId, maxRows],
    queryFn: () => ragApi.listAllRagEvaluationResults(runId, { maxRows }),
    enabled: Boolean(runId),
    ...options,
  })
}

export function useRagEvaluationFailuresQuery(runId, params = {}, options = {}) {
  return useQuery({
    queryKey: ragEvaluationKeys.failures(runId, params),
    queryFn: () => ragApi.listRagEvaluationFailures(runId, params),
    enabled: Boolean(runId),
    ...options,
  })
}

export function useRagTraceQuery(traceId) {
  return useQuery({
    queryKey: ragEvaluationKeys.trace(traceId),
    queryFn: () => ragApi.getRagTrace(traceId),
    enabled: Boolean(traceId),
  })
}

export function useDatasetsQuery(enabled = true) {
  return useQuery({
    queryKey: ragEvaluationKeys.datasets({ limit: 100 }),
    queryFn: () => ragApi.listDatasets({ limit: 100 }),
    enabled,
  })
}

export function useDatasetVersionsQuery(datasetId) {
  return useQuery({
    queryKey: ragEvaluationKeys.versions(datasetId),
    queryFn: () => ragApi.listDatasetVersions(datasetId),
    enabled: Boolean(datasetId),
  })
}

export function useDatasetVersionPreflightQuery(datasetId, versionId, options = {}) {
  return useQuery({
    queryKey: ragEvaluationKeys.preflight(datasetId, versionId),
    queryFn: () =>
      typeof ragApi.getDatasetVersionPreflight === 'function'
        ? ragApi.getDatasetVersionPreflight(datasetId, versionId)
        : Promise.resolve(null),
    enabled: Boolean(datasetId && versionId),
    staleTime: 60 * 1000,
    ...options,
  })
}

export function useDatasetItemsQuery(datasetId, versionId, options = {}) {
  return useQuery({
    queryKey: ragEvaluationKeys.items(datasetId, versionId, { limit: 100 }),
    queryFn: () => ragApi.listDatasetItems(datasetId, versionId, { limit: 100 }),
    enabled: Boolean(datasetId && versionId),
    ...options,
  })
}

export function useAllDatasetItemsQuery(
  datasetId,
  versionId,
  { maxRows = 1000 } = {},
  options = {}
) {
  return useQuery({
    queryKey: ['qa-datasets', 'all-items', datasetId, versionId, maxRows],
    queryFn: () => ragApi.listAllDatasetItems(datasetId, versionId, { maxRows }),
    enabled: Boolean(datasetId && versionId),
    ...options,
  })
}

export function useDatasetItemQuery(datasetId, versionId, itemId) {
  return useQuery({
    queryKey: ragEvaluationKeys.item(datasetId, versionId, itemId),
    queryFn: () => ragApi.getDatasetItem(datasetId, versionId, itemId),
    enabled: Boolean(datasetId && versionId && itemId),
  })
}

/** 新建评测：成功后失效列表。 */
export function useCreateRagEvaluation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: payload => ragApi.createRagEvaluation(payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ragEvaluationKeys.all }),
  })
}

/** 重试失败样本（后端新建子 Run，保留历史）。 */
export function useRetryRagEvaluation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: runId => ragApi.retryRagEvaluation(runId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ragEvaluationKeys.all }),
  })
}

/** 取消进行中的评测 Run。 */
export function useCancelRagEvaluation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: runId => ragApi.cancelRagEvaluation(runId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ragEvaluationKeys.all }),
  })
}

const EMPTY_CASE_REVIEWS = {
  items: [],
  summary: { total_reviewed: 0, passed: 0, failed: 0, pending: 0, by_root_cause: {} },
}

/** 查询某次评测下的 Case 人工复核记录与汇总。 */
export function useRagCaseReviewsQuery(runId) {
  return useQuery({
    queryKey: ragEvaluationKeys.reviews(runId),
    queryFn: () =>
      typeof ragApi.listRagCaseReviews === 'function'
        ? ragApi.listRagCaseReviews(runId)
        : Promise.resolve(EMPTY_CASE_REVIEWS),
    enabled: Boolean(runId),
  })
}

/** 保存单条 Case 的人工复核判定与归因。 */
export function useUpsertRagCaseReview(runId) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ itemId, payload }) => ragApi.upsertRagCaseReview(runId, itemId, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ragEvaluationKeys.reviews(runId) })
      queryClient.invalidateQueries({ queryKey: ragEvaluationKeys.detail(runId) })
    },
  })
}

/** 将 kb_gap 类型 Badcase 一键转为知识库缺口。 */
export function usePromoteRagCaseToGap(runId) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ itemId, payload }) => ragApi.promoteRagCaseToGap(runId, itemId, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ragEvaluationKeys.reviews(runId) })
      queryClient.invalidateQueries({ queryKey: ragEvaluationKeys.detail(runId) })
    },
  })
}

/** 针对 Badcase 发起调参专项回归。 */
export function useRerunRagBadcases() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ runId, payload }) => ragApi.rerunRagBadcases(runId, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ragEvaluationKeys.all })
    },
  })
}

const EMPTY_CALIBRATION = {
  dataset_id: null,
  days: 30,
  total_reviews: 0,
  confirmed_reviews: 0,
  verdict_counts: { pass: 0, fail: 0, pending: 0 },
  root_cause_counts: {
    retrieval_miss: 0,
    ranking_low: 0,
    hallucination: 0,
    kb_gap: 0,
    judge_error: 0,
    other: 0,
  },
  judge_error_rate: null,
  score_alignment: {
    paired_count: 0,
    aligned_metric: 'answer_correctness',
    mae: null,
    mean_bias: null,
  },
}

/** 查询按数据集聚合的多轮趋势（默认隔离 Badcase 子集 Run）。 */
export function useRagEvaluationTrendsQuery(params = {}, options = {}) {
  return useQuery({
    queryKey: ragEvaluationKeys.trends(params),
    queryFn: () =>
      typeof ragApi.getRagEvaluationTrends === 'function'
        ? ragApi.getRagEvaluationTrends(params)
        : Promise.resolve({
            dataset_id: params.dataset_id || null,
            include_subset_runs: Boolean(params.include_subset_runs),
            items: [],
          }),
    enabled: Boolean(params?.dataset_id),
    ...options,
  })
}

/** 查询 Judge 人工校准与根因分布看板。 */
export function useRagEvaluationCalibrationQuery(params = {}, options = {}) {
  return useQuery({
    queryKey: ragEvaluationKeys.calibration(params),
    queryFn: () =>
      typeof ragApi.getRagEvaluationCalibration === 'function'
        ? ragApi.getRagEvaluationCalibration(params)
        : Promise.resolve(EMPTY_CALIBRATION),
    ...options,
  })
}

/** BYO-Traces 离线日志导入评测（Phase 4 1B）。 */
export function useImportByoTraces() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: payload => ragApi.importByoTraces(payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ragEvaluationKeys.all }),
  })
}

/** 服务端纵向复测对比（四态迁移与探针差值，Phase 4 1B）。 */
export function useRagCompareQuery(baselineRunId, candidateRunId, options = {}) {
  return useQuery({
    queryKey: ragEvaluationKeys.compare(baselineRunId, candidateRunId),
    queryFn: () =>
      typeof ragApi.compareRagEvaluations === 'function'
        ? ragApi.compareRagEvaluations({
            baseline_run_id: baselineRunId,
            candidate_run_id: candidateRunId,
          })
        : Promise.resolve(null),
    enabled: Boolean(baselineRunId && candidateRunId),
    ...options,
  })
}

/** 获取单次 Run 的《RAG 知识库优化整改清单》（Phase 4 1B）。 */
export function useRagRemediationPlanQuery(runId, options = {}) {
  return useQuery({
    queryKey: ragEvaluationKeys.remediationPlan(runId),
    queryFn: () =>
      typeof ragApi.getRagRemediationPlan === 'function'
        ? ragApi.getRagRemediationPlan(runId, 'json')
        : Promise.resolve(null),
    enabled: Boolean(runId),
    ...options,
  })
}

/** 单题 Playground 即时重跑与评分诊断。 */
export function useRunRagPlayground() {
  return useMutation({
    mutationFn: payload => ragApi.runRagPlayground(payload),
  })
}
