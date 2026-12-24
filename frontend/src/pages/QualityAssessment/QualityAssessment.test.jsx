import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import QualityAssessment from './index'
import { listQualityResults, listQualityRuns } from '../../api/quality'
import { useTaskStream } from '../../hooks/useTaskStream'
import { useDatasourceStore } from '../../stores/datasourceStore'

vi.mock('../../api/quality', () => ({
  triggerQuality: vi.fn(),
  listQualityResults: vi.fn(),
  reviewQuality: vi.fn(),
  listQualityRuns: vi.fn(),
  compareQualityRuns: vi.fn(),
}))
vi.mock('../../api/datasources', () => ({
  listDataSources: vi.fn(),
  getDataSource: vi.fn(),
  createDataSource: vi.fn(),
  updateDataSource: vi.fn(),
  deleteDataSource: vi.fn(),
  uploadDataSourceFile: vi.fn(),
}))
vi.mock('../../hooks/useTaskStream', () => ({
  useTaskStream: vi.fn(() => ({ connected: false })),
}))

const RESULT = {
  id: 'q-1',
  data_id: 'cd-1',
  overall_score: 82,
  needs_review: true,
  quality_level: 'good',
  dimensions: {},
  agent_version: 'v1.0.0',
  created_at: '2026-10-24T10:00:00Z',
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <QualityAssessment />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('QualityAssessmentPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useDatasourceStore.setState({ currentId: 'ds-1' })
    listQualityResults.mockResolvedValue({
      items: [RESULT],
      pagination: { page: 1, limit: 10, total: 1, pages: 1 },
      summary: { total: 1, avg_overall_score: 82, needs_review_count: 1 },
    })
    // 只有一个批次 → 批次对比面板展示引导态（不引入与 4 档概览重名的文案）
    listQualityRuns.mockResolvedValue({ items: [] })
  })

  afterEach(() => useDatasourceStore.setState({ currentId: null }))

  it('展示平均分/待复核、4 档概览与结果行', async () => {
    renderPage()

    expect(await screen.findByRole('heading', { name: '质量评估' })).toBeInTheDocument()
    expect((await screen.findAllByText('82.0')).length).toBeGreaterThanOrEqual(2)
    expect(screen.getByText('优秀')).toBeInTheDocument()
    expect(screen.getAllByText('良好').length).toBeGreaterThan(0)
    expect(screen.getByText('合格')).toBeInTheDocument()
    expect(screen.getByText('较差')).toBeInTheDocument()
    expect(screen.getByText('待复核')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '查看详情' })).toHaveAttribute(
      'href',
      '/quality-assessment/q-1'
    )
  })

  it('打开新建评估任务弹窗', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByRole('heading', { name: '质量评估' })

    await user.click(screen.getByRole('button', { name: '新建评估任务' }))

    expect(await screen.findByRole('dialog', { name: '新建评估任务' })).toBeInTheDocument()
  })

  it('未选择数据源时展示引导', async () => {
    useDatasourceStore.setState({ currentId: null })
    renderPage()

    expect(await screen.findByText('尚未选择数据源')).toBeInTheDocument()
    expect(listQualityResults).not.toHaveBeenCalled()
  })

  it('评估任务 completed 后自动刷新结果', async () => {
    let calls = 0
    listQualityResults.mockReset()
    listQualityResults.mockImplementation(() => {
      calls += 1
      return Promise.resolve(
        calls <= 2
          ? {
              items: [],
              pagination: { page: 1, limit: 10, total: 0, pages: 0 },
              summary: { total: 0, avg_overall_score: 0, needs_review_count: 0 },
            }
          : {
              items: [RESULT],
              pagination: { page: 1, limit: 10, total: 1, pages: 1 },
              summary: { total: 1, avg_overall_score: 82, needs_review_count: 1 },
            }
      )
    })

    renderPage()
    expect(await screen.findByText('暂无评估结果，先新建评估任务')).toBeInTheDocument()

    const { onTasks } = useTaskStream.mock.calls.at(-1)[1]
    act(() => {
      onTasks({
        items: [{ id: 't-eval', task_type: 'evaluate', status: 'completed' }],
      })
    })

    expect((await screen.findAllByText('82.0')).length).toBeGreaterThanOrEqual(2)
  })

  it('数据源 404 时清理本地选中项并展示引导', async () => {
    useDatasourceStore.setState({ currentId: 'ds-deleted' })
    listQualityResults.mockRejectedValue({ status: 404, code: 'NOT_FOUND' })
    renderPage()

    await waitFor(() => expect(useDatasourceStore.getState().currentId).toBeNull())
    expect(await screen.findByText('尚未选择数据源')).toBeInTheDocument()
  })

  it('指标卡与 4 档分布共用同一聚合口径：小样本加注仅供参考，空样本显示 —', async () => {
    const threeItems = [
      { ...RESULT, id: 'q-ex', overall_score: 91, quality_level: 'excellent' },
      { ...RESULT, id: 'q-gd', overall_score: 88, quality_level: 'good' },
      { ...RESULT, id: 'q-fr', overall_score: 64, quality_level: 'fair' },
    ]
    listQualityResults.mockResolvedValue({
      items: threeItems,
      pagination: { page: 1, limit: 10, total: 3, pages: 1 },
      summary: { total: 3, avg_overall_score: 81.0, needs_review_count: 1 },
    })
    const { unmount } = renderPage()

    expect(await screen.findByText('81.0')).toBeInTheDocument()
    expect(screen.getAllByText('33%').length).toBeGreaterThanOrEqual(2)
    expect(screen.getByText('样本较少（n=3），当前均值与占比指标仅供参考。')).toBeInTheDocument()
    unmount()

    listQualityResults.mockResolvedValue({
      items: [],
      pagination: { page: 1, limit: 10, total: 0, pages: 0 },
      summary: { total: 0, avg_overall_score: 0, needs_review_count: 0 },
    })
    renderPage()

    expect(await screen.findByText('暂无评估结果，先新建评估任务')).toBeInTheDocument()
    expect(screen.queryByText('0%')).toBeNull()
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(5)
  })
})
