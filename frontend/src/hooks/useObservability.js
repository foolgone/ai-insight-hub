import { useQuery } from '@tanstack/react-query'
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
