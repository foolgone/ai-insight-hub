import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import * as insightsApi from '../api/insights'

export const insightKeys = {
  all: ['insights'],
  latest: datasourceId => ['insights', 'latest', datasourceId],
  summaries: datasourceId => ['insights', 'summaries', datasourceId],
}

/** 最新对话洞察结果（无数据源时不请求）。 */
export function useLatestInsightsQuery(datasourceId) {
  return useQuery({
    queryKey: insightKeys.latest(datasourceId),
    queryFn: () => insightsApi.getLatestInsights(datasourceId),
    enabled: Boolean(datasourceId),
    staleTime: 30_000,
  })
}

/** 触发新的对话洞察分析任务。 */
export function useTriggerInsights() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ datasourceId, payload }) => insightsApi.triggerInsights(datasourceId, payload),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: insightKeys.latest(variables.datasourceId) })
    },
  })
}

/** 转写摘要（无数据源时不请求）。 */
export function useSummariesQuery(datasourceId) {
  return useQuery({
    queryKey: insightKeys.summaries(datasourceId),
    queryFn: () => insightsApi.listTranscriptSummaries(datasourceId),
    enabled: Boolean(datasourceId),
    staleTime: 30_000,
  })
}
