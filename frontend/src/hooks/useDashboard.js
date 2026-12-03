import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getDashboardSummary } from '../api/dashboard'
import { pollIntervalWithRateLimit } from '../lib/polling'
import { QUALITY_LEVELS } from '../lib/quality'

const REFRESH_INTERVAL = 30000
const dashboardPollInterval = query => pollIntervalWithRateLimit(REFRESH_INTERVAL, query)

const EMPTY_QUALITY_DISTRIBUTION = QUALITY_LEVELS.map(level => ({
  key: level.key,
  name: level.label,
  value: 0,
}))

/**
 * Dashboard 聚合数据（P2-7）：单请求 GET /api/v1/dashboard/summary，
 * 返回 4 卡计数、全量 SQL 聚合的质量分布、近 7 天任务趋势与最近任务。
 * @param {string|null|undefined} datasourceId
 */
export function useDashboard(datasourceId) {
  const summaryQuery = useQuery({
    queryKey: ['dashboard', 'summary', datasourceId ?? null],
    queryFn: () =>
      getDashboardSummary({
        ...(datasourceId ? { datasource_id: datasourceId } : {}),
        days: 7,
        recent_limit: 5,
      }),
    refetchInterval: dashboardPollInterval,
  })

  const stats = useMemo(() => {
    const counts = summaryQuery.data?.counts || {}
    return [
      { key: 'datasources', label: '数据源', value: counts.datasources ?? 0 },
      { key: 'tasks', label: '清洗任务', value: counts.tasks ?? 0 },
      { key: 'knowledge', label: '知识条目', value: counts.knowledge ?? 0 },
      { key: 'reports', label: '报告数', value: counts.reports ?? 0 },
    ]
  }, [summaryQuery.data])

  const qualityDistribution = useMemo(
    () => summaryQuery.data?.quality_distribution || EMPTY_QUALITY_DISTRIBUTION,
    [summaryQuery.data]
  )

  const trendData = useMemo(
    () =>
      (summaryQuery.data?.trend || []).map(item => ({
        name: item.name,
        value: item.value ?? 0,
      })),
    [summaryQuery.data]
  )

  const recentTasks = useMemo(() => summaryQuery.data?.recent_tasks || [], [summaryQuery.data])

  return {
    stats,
    qualityDistribution,
    trendData,
    recentTasks,
    isLoading: summaryQuery.isLoading,
    error: summaryQuery.error || null,
    refetch: () => summaryQuery.refetch(),
    hasDatasource: Boolean(datasourceId),
  }
}
