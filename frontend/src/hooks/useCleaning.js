import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import * as cleaningApi from '../api/cleaning'
import { taskKeys } from './useTasks'

/** 清洗结果 Query key。 */
export const cleanedDataKeys = {
  all: ['cleaned-data'],
  list: (datasourceId, params) => ['cleaned-data', datasourceId, 'list', params],
  detail: (datasourceId, dataId) => ['cleaned-data', datasourceId, 'detail', dataId],
  columns: datasourceId => ['cleaned-data', datasourceId, 'columns'],
  reviewSummary: datasourceId => ['cleaned-data', datasourceId, 'review-summary'],
}

/**
 * 清洗人工筛选进度与三区分流统计。
 * @param {string|null|undefined} datasourceId
 * @param {Object} [options]
 */
export function useCleanedDataReviewSummaryQuery(datasourceId, options = {}) {
  return useQuery({
    queryKey: cleanedDataKeys.reviewSummary(datasourceId),
    queryFn: () => cleaningApi.getCleanedDataReviewSummary(datasourceId),
    enabled: Boolean(datasourceId),
    ...options,
  })
}

/**
 * 探测数据源表头与推荐列映射。
 * @param {string|null|undefined} datasourceId
 * @param {Object} [options]
 */
export function useDatasourceColumnsQuery(datasourceId, options = {}) {
  return useQuery({
    queryKey: cleanedDataKeys.columns(datasourceId),
    queryFn: () => cleaningApi.inspectDatasourceColumns(datasourceId),
    enabled: Boolean(datasourceId),
    staleTime: 60 * 1000,
    ...options,
  })
}

/**
 * 清洗结果列表查询（按当前数据源；无数据源时不请求）。
 * @param {string|null|undefined} datasourceId
 * @param {Object} [params]
 * @param {Object} [options]
 */
export function useCleanedDataQuery(datasourceId, params = {}, options = {}) {
  return useQuery({
    queryKey: cleanedDataKeys.list(datasourceId, params),
    queryFn: () => cleaningApi.listCleanedData(datasourceId, params),
    enabled: Boolean(datasourceId),
    ...options,
  })
}

/**
 * 清洗结果详情查询。
 * @param {string|null|undefined} datasourceId
 * @param {string|null|undefined} dataId
 * @param {Object} [options]
 */
export function useCleanedDataDetailQuery(datasourceId, dataId, options = {}) {
  return useQuery({
    queryKey: cleanedDataKeys.detail(datasourceId, dataId),
    queryFn: () => cleaningApi.getCleanedData(datasourceId, dataId),
    enabled: Boolean(datasourceId && dataId),
    ...options,
  })
}

/** 触发清洗并失效任务列表。 */
export function useStartCleaning() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ datasourceId, dataIds, config }) =>
      cleaningApi.startCleaning(datasourceId, { dataIds, config }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: taskKeys.all }),
  })
}

/** 单条清洗结果人工复核/修正。 */
export function useReviewCleanedData() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ datasourceId, dataId, payload }) =>
      cleaningApi.reviewCleanedData(datasourceId, dataId, payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: cleanedDataKeys.all }),
  })
}

/** 批量审核清洗结果（按勾选 ID：通过 / 丢弃 / 重置待复核）。 */
export function useBatchReviewCleanedData() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ datasourceId, payload }) =>
      cleaningApi.batchReviewCleanedData(datasourceId, payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: cleanedDataKeys.all }),
  })
}

/** 按当前筛选条件一键批量审核（跨页 / 按三区一键通过或丢弃）。 */
export function useBatchReviewCleanedDataByFilter() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ datasourceId, payload }) =>
      cleaningApi.batchReviewCleanedDataByFilter(datasourceId, payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: cleanedDataKeys.all }),
  })
}
