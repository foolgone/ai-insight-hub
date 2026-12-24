import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import Dashboard from './index'
import { seedDemoData } from '../../api/demo'
import { getDashboardSummary } from '../../api/dashboard'
import { useAuthStore } from '../../stores/authStore'
import { useDatasourceStore } from '../../stores/datasourceStore'

vi.mock('../../api/demo', () => ({
  seedDemoData: vi.fn(),
  resetDemoData: vi.fn(),
}))

vi.mock('../../api/dashboard', () => ({
  getDashboardSummary: vi.fn(),
}))
vi.mock('../../api/cost', () => ({
  getCostSummary: vi.fn().mockResolvedValue({
    days: 7,
    total_calls: 0,
    success_calls: 0,
    failed_calls: 0,
    input_tokens: 0,
    output_tokens: 0,
    total_tokens: 0,
    total_cost: 0,
    daily_limit: 0,
    today_cost: 0,
    key_source: { server_calls: 0, server_cost: 0, user_calls: 0, user_cost: 0 },
    daily: [],
    by_model: [],
  }),
}))

function renderDashboard() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('DashboardPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useDatasourceStore.setState({ currentId: 'ds-1' })
    getDashboardSummary.mockResolvedValue({
      counts: { datasources: 3, tasks: 9, knowledge: 7, reports: 2 },
      quality_distribution: [
        { key: 'excellent', name: '优秀', value: 0 },
        { key: 'good', name: '良好', value: 1 },
        { key: 'fair', name: '合格', value: 0 },
        { key: 'poor', name: '较差', value: 0 },
      ],
      trend: [{ date: '2026-12-03', name: '12-03', value: 1 }],
      recent_tasks: [
        {
          id: 'task-1234-abcd',
          task_type: 'clean',
          status: 'completed',
          created_at: new Date().toISOString(),
        },
      ],
    })
  })

  afterEach(() => {
    useDatasourceStore.setState({ currentId: null })
    useAuthStore.setState({ user: null })
  })

  it('渲染 4 张统计卡、趋势图、质量分布与最近任务', async () => {
    renderDashboard()

    expect(await screen.findByRole('heading', { name: '数据概览' })).toBeInTheDocument()
    expect(screen.getByText('数据源')).toBeInTheDocument()
    expect(screen.getByText('清洗任务')).toBeInTheDocument()
    expect(screen.getByText('知识条目')).toBeInTheDocument()
    expect(screen.getByText('报告数')).toBeInTheDocument()
    expect(screen.getByText('3')).toBeInTheDocument()
    expect(screen.getByText('9')).toBeInTheDocument()
    expect(screen.getByText('7')).toBeInTheDocument()
    expect(screen.getByText('2')).toBeInTheDocument()

    expect(screen.getByRole('region', { name: '处理量趋势（最近 7 天）' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: '质量分布（最近 100 条样本）' })).toBeInTheDocument()
    expect(screen.getByText('task-123')).toBeInTheDocument()
  })

  it('未选择数据源时质量分布显示引导', async () => {
    useDatasourceStore.setState({ currentId: null })
    renderDashboard()

    expect(await screen.findByText('尚未选择数据源')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '去数据源管理' })).toHaveAttribute(
      'href',
      '/data-sources'
    )
  })

  it('管理员可触发初始化与重置演示数据；普通用户隐藏', async () => {
    const user = userEvent.setup()
    useAuthStore.setState({ user: { id: 'u1', role: 'admin', name: 'Admin' } })
    seedDemoData.mockResolvedValue({
      datasource_id: 'demo-ds-1',
      datasource_name: '电商客服示例数据集（演示）',
      reset: false,
      dialogues: 3,
      analyses: 1,
      faqs: 4,
      reports: 1,
    })

    const { unmount } = renderDashboard()
    await screen.findByRole('heading', { name: '数据概览' })

    await user.click(screen.getByRole('button', { name: '初始化演示数据' }))
    await user.click(await screen.findByRole('button', { name: '确认初始化' }))
    await waitFor(() => expect(seedDemoData).toHaveBeenCalledWith({ reset: false }))

    await user.click(screen.getByRole('button', { name: '重置演示数据' }))
    await user.click(await screen.findByRole('button', { name: '确认重置' }))
    await waitFor(() => expect(seedDemoData).toHaveBeenCalledWith({ reset: true }))

    unmount()
    useAuthStore.setState({ user: { id: 'u2', role: 'user', name: 'Normal' } })
    renderDashboard()
    await screen.findByRole('heading', { name: '数据概览' })
    expect(screen.queryByRole('button', { name: '初始化演示数据' })).toBeNull()
    expect(screen.queryByRole('button', { name: '重置演示数据' })).toBeNull()
  })

  it('近 7 天趋势全 0 且有历史任务时展示窗口提示与查看全部任务入口；无数据时展示数据接入后展示', async () => {
    getDashboardSummary.mockResolvedValueOnce({
      counts: { datasources: 1, tasks: 5, knowledge: 4, reports: 1 },
      quality_distribution: [{ key: 'excellent', name: '优秀', value: 1 }],
      trend: [{ date: '2026-12-24', name: '12-24', value: 0 }],
      recent_tasks: [],
    })
    const { unmount } = renderDashboard()

    expect(await screen.findByText('近 7 天暂无处理量')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '查看全部任务' })).toHaveAttribute(
      'href',
      '/data-cleaning'
    )
    unmount()

    getDashboardSummary.mockResolvedValueOnce({
      counts: { datasources: 0, tasks: 0, knowledge: 0, reports: 0 },
      quality_distribution: [],
      trend: [{ date: '2026-12-24', name: '12-24', value: 0 }],
      recent_tasks: [],
    })
    renderDashboard()

    const trendRegion = await screen.findByRole('region', { name: '处理量趋势（最近 7 天）' })
    expect(trendRegion).toHaveTextContent('数据接入后展示')
    expect(screen.queryByRole('link', { name: '查看全部任务' })).toBeNull()
  })
})
