import { useQuery } from '@tanstack/react-query'
import { getCostSummary } from '../api/cost'

export const costKeys = {
  summary: days => ['cost', 'summary', days],
}

export function useCostSummaryQuery(days = 7) {
  return useQuery({
    queryKey: costKeys.summary(days),
    queryFn: () => getCostSummary({ days }),
    staleTime: 60_000,
  })
}
