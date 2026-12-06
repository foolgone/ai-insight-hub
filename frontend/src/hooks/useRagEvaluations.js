import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import * as ragApi from '../api/ragEvaluations'
import { pollIntervalWithRateLimit } from '../lib/polling'

export const ragEvaluationKeys = {
  all: ['rag-evaluations'],
  list: (params = {}) => ['rag-evaluations', 'list', params],
  detail: runId => ['rag-evaluations', 'detail', runId],
  results: (runId, params = {}) => ['rag-evaluations', 'results', runId, params],
  failures: (runId, params = {}) => ['rag-evaluations', 'failures', runId, params],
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
