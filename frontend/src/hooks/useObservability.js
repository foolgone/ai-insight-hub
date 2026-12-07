import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import * as obsApi from '../api/observability'

export const observabilityKeys = {
  all: ['observability'],
  overview: (params = {}) => ['observability', 'overview', params],
  traces: (params = {}) => ['observability', 'traces', params],
  traceDetail: traceId => ['observability', 'trace', traceId],
}

export function useObservabilityOverviewQuery(params = {}) {
  return useQuery({
    queryKey: observabilityKeys.overview(params),
    queryFn: () => obsApi.getObservabilityOverview(params),
  })
}

export function useObservabilityTracesQuery(params = {}, options = {}) {
  return useQuery({
    queryKey: observabilityKeys.traces(params),
    queryFn: () => obsApi.listObservabilityTraces(params),
    ...options,
  })
}

export function useObservabilityTraceDetailQuery(traceId) {
  return useQuery({
    queryKey: observabilityKeys.traceDetail(traceId),
    queryFn: () => obsApi.getObservabilityTraceDetail(traceId),
    enabled: Boolean(traceId),
  })
}

/** 将 Trace 一键回流沉淀到 QA 评测集草稿。 */
export function usePromoteTraceToDatasetItem() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ traceId, payload }) => obsApi.promoteTraceToDatasetItem(traceId, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['qa-datasets'] })
      queryClient.invalidateQueries({ queryKey: observabilityKeys.all })
    },
  })
}
