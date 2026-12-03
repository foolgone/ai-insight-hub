import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { format, subDays } from 'date-fns'
import { useDashboard } from './useDashboard'
import { useQualityResultsQuery, useReviewQuality, useTriggerQuality } from './useQuality'
import { getDashboardSummary } from '../api/dashboard'
import { listQualityResults, reviewQuality, triggerQuality } from '../api/quality'

vi.mock('../api/dashboard', () => ({
  getDashboardSummary: vi.fn(),
}))
vi.mock('../api/quality', () => ({
  triggerQuality: vi.fn(),
  listQualityResults: vi.fn(),
  reviewQuality: vi.fn(),
}))

function wrapper({ children }) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  })
  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
}

const today = format(new Date(), 'yyyy-MM-dd')
const yesterday = format(subDays(new Date(), 1), 'yyyy-MM-dd')

describe('useDashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    const trend = Array.from({ length: 7 }).map((_, index) => {
      const day = subDays(new Date(), 6 - index)
      const dateStr = format(day, 'yyyy-MM-dd')
      return {
        date: dateStr,
        name: format(day, 'MM-dd'),
        value: dateStr === today ? 2 : dateStr === yesterday ? 3 : 0,
      }
    })
    getDashboardSummary.mockImplementation(async params => ({
      counts: {
        datasources: 3,
        tasks: 5,
        knowledge: params?.datasource_id ? 7 : 0,
        reports: params?.datasource_id ? 2 : 0,
      },
      quality_distribution: [
        { key: 'excellent', name: '优秀', value: params?.datasource_id ? 1 : 0 },
        { key: 'good', name: '良好', value: params?.datasource_id ? 1 : 0 },
        { key: 'fair', name: '合格', value: params?.datasource_id ? 1 : 0 },
        { key: 'poor', name: '较差', value: params?.datasource_id ? 1 : 0 },
      ],
      trend,
      recent_tasks: [
        { id: 't1', task_type: 'clean', status: 'completed', created_at: `${today}T10:00:00` },
        { id: 't2', task_type: 'clean', status: 'failed', created_at: `${today}T09:00:00` },
        { id: 't3', task_type: 'clean', status: 'completed', created_at: `${yesterday}T10:00:00` },
        { id: 't4', task_type: 'clean', status: 'completed', created_at: `${yesterday}T09:00:00` },
        { id: 't5', task_type: 'clean', status: 'completed', created_at: `${yesterday}T08:00:00` },
      ],
    }))
  })

  it('聚合 4 卡、7 天趋势、质量分布与最近任务', async () => {
    const { result } = renderHook(() => useDashboard('ds-1'), { wrapper })

    await waitFor(() => expect(result.current.isLoading).toBe(false))

    expect(getDashboardSummary).toHaveBeenCalledWith({
      datasource_id: 'ds-1',
      days: 7,
      recent_limit: 5,
    })
    expect(result.current.stats.map(item => item.value)).toEqual([3, 5, 7, 2])
    expect(result.current.qualityDistribution.map(item => item.value)).toEqual([1, 1, 1, 1])
    expect(result.current.trendData).toHaveLength(7)
    expect(result.current.trendData[6].value).toBe(2)
    expect(result.current.recentTasks).toHaveLength(5)
  })

  it('无数据源时不传 datasource_id，知识/报告为 0', async () => {
    const { result } = renderHook(() => useDashboard(null), { wrapper })

    await waitFor(() => expect(result.current.isLoading).toBe(false))

    expect(getDashboardSummary).toHaveBeenCalledWith({ days: 7, recent_limit: 5 })
    expect(result.current.stats.map(item => item.value)).toEqual([3, 5, 0, 0])
  })
})

describe('useQuality', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    listQualityResults.mockResolvedValue({ items: [], pagination: { total: 0 } })
    triggerQuality.mockResolvedValue({ task_id: 't-1' })
    reviewQuality.mockResolvedValue({ id: 'q-1', decision: 'approved' })
  })

  it('质量列表按数据源启用', async () => {
    const disabled = renderHook(() => useQualityResultsQuery(null, {}), { wrapper })
    expect(disabled.result.current.fetchStatus).toBe('idle')

    const { result } = renderHook(() => useQualityResultsQuery('ds-1', { page: 1 }), {
      wrapper,
    })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(listQualityResults).toHaveBeenCalledWith('ds-1', { page: 1 })
  })

  it('触发评估与复核 mutation', async () => {
    const triggerHook = renderHook(() => useTriggerQuality(), { wrapper })
    await act(() =>
      triggerHook.result.current.mutateAsync({
        datasourceId: 'ds-1',
        dimensions: ['accuracy'],
        threshold: 70,
      })
    )
    expect(triggerQuality).toHaveBeenCalledWith('ds-1', {
      dataIds: undefined,
      dimensions: ['accuracy'],
      threshold: 70,
    })

    const reviewHook = renderHook(() => useReviewQuality(), { wrapper })
    await act(() =>
      reviewHook.result.current.mutateAsync({
        datasourceId: 'ds-1',
        resultId: 'q-1',
        payload: { decision: 'approved' },
      })
    )
    expect(reviewQuality).toHaveBeenCalledWith('ds-1', 'q-1', { decision: 'approved' })
  })
})
