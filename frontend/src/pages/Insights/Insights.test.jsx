import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import Insights from './index'
import { getLatestInsights, triggerInsights } from '../../api/insights'
import { listQualityRuns } from '../../api/quality'
import { useAuthStore } from '../../stores/authStore'
import { useDatasourceStore } from '../../stores/datasourceStore'

vi.mock('../../api/insights', () => ({
  getLatestInsights: vi.fn(),
  triggerInsights: vi.fn(),
  listTranscriptSummaries: vi.fn(),
}))
vi.mock('../../api/quality', () => ({
  listQualityRuns: vi.fn(),
  compareInsightRuns: vi.fn(),
}))
vi.mock('../../components/Chart', () => ({
  Chart: ({ title, data }) => (
    <div data-testid="mock-chart">
      <span>{title}</span>
      <span>{data?.length ?? 0}</span>
    </div>
  ),
}))

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <Insights />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('InsightsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAuthStore.setState({ user: { id: 'u1', email: 'demo@example.com', role: 'user' } })
    useDatasourceStore.setState({ currentId: 'ds-1' })
    listQualityRuns.mockResolvedValue({ items: [] })
  })

  afterEach(() => {
    useAuthStore.setState({ user: null })
    useDatasourceStore.setState({ currentId: null })
  })

  it('渲染情感分布、意图分布、痛点与高频提问并支持发起洞察分析', async () => {
    getLatestInsights.mockResolvedValue({
      datasource_id: 'ds-1',
      status: 'completed',
      sentiment_distribution: { 正面: 0.42, 中性: 0.38, 负面: 0.2 },
      intent_distribution: { 物流发货咨询: 14, 退款与售后进度: 11 },
      top_questions: [{ question: '订单什么时候发货？', frequency: 14, category: '物流' }],
      pain_points: [
        {
          issue: '退款处理时效表述模糊',
          frequency: 11,
          severity: 'high',
          suggestions: '明确 3-5 个工作日原路退回',
        },
      ],
      emerging_topics: ['专票开具'],
      created_at: '2026-12-01T10:00:00Z',
    })
    triggerInsights.mockResolvedValue({ task_id: 't-ins-1', status: 'pending' })

    const user = userEvent.setup()
    renderPage()

    expect(await screen.findByRole('heading', { name: '对话洞察' })).toBeInTheDocument()
    expect(await screen.findByText('退款处理时效表述模糊')).toBeInTheDocument()
    expect(screen.getByText('订单什么时候发货？')).toBeInTheDocument()
    expect(screen.getByText('# 专票开具')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '刷新' }))
    await user.click(screen.getByRole('button', { name: '发起洞察分析' }))
    expect(triggerInsights).toHaveBeenCalledWith('ds-1', {
      analyze_sentiment: true,
      identify_trends: true,
      find_pain_points: true,
    })
  })

  it('无洞察结果时展示空态引导并可发起分析', async () => {
    getLatestInsights.mockResolvedValue({ datasource_id: 'ds-1', status: 'empty' })
    renderPage()
    expect(await screen.findByText('暂无洞察分析结果')).toBeInTheDocument()
  })

  it('未选择数据源时展示引导', async () => {
    useDatasourceStore.setState({ currentId: null })
    renderPage()
    expect(await screen.findByText('尚未选择数据源')).toBeInTheDocument()
  })

  it('有摘要但痛点为空时展示一致的分析说明；分析中显示痛点提取中', async () => {
    getLatestInsights.mockResolvedValueOnce({
      datasource_id: 'ds-1',
      status: 'completed',
      sentiment_distribution: { 正面: 0.8, 中性: 0.2 },
      intent_distribution: { 物流发货咨询: 10 },
      top_questions: [{ question: '什么时候发货？', frequency: 10 }],
      pain_points: [],
      emerging_topics: [],
    })
    const { unmount } = renderPage()

    expect(
      await screen.findByText(
        '已完成本轮洞察分析（覆盖 1 类意图、1 个高频提问），当前样本中未聚出显著负面痛点。'
      )
    ).toBeInTheDocument()
    expect(screen.queryByText('暂无洞察分析结果')).toBeNull()
    unmount()

    getLatestInsights.mockResolvedValueOnce({
      datasource_id: 'ds-1',
      status: 'running',
      pain_points: [],
      intent_distribution: {},
      top_questions: [],
      sentiment_distribution: {},
      emerging_topics: [],
    })
    renderPage()
    expect(await screen.findByText('痛点提取中，完成后将自动展示识别结果…')).toBeInTheDocument()
  })
})
