import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import DataCleaning from './index'
import { cancelTask, listTasks, retryTask } from '../../api/tasks'
import {
  batchReviewCleanedData,
  batchReviewCleanedDataByFilter,
  getCleanedDataReviewSummary,
  inspectDatasourceColumns,
  listCleanedData,
  reviewCleanedData,
} from '../../api/cleaning'
import { listDataSources, listRawData } from '../../api/datasources'
import { useTaskStream } from '../../hooks/useTaskStream'
import { useDatasourceStore } from '../../stores/datasourceStore'

vi.mock('../../api/tasks', () => ({
  listTasks: vi.fn(),
  getTask: vi.fn(),
  cancelTask: vi.fn(),
  retryTask: vi.fn(),
}))
vi.mock('../../api/cleaning', () => ({
  startCleaning: vi.fn(),
  inspectDatasourceColumns: vi.fn(),
  listCleanedData: vi.fn(),
  getCleanedData: vi.fn(),
  getCleanedDataReviewSummary: vi.fn(),
  reviewCleanedData: vi.fn(),
  batchReviewCleanedData: vi.fn(),
  batchReviewCleanedDataByFilter: vi.fn(),
}))
vi.mock('../../api/datasources', () => ({
  listDataSources: vi.fn(),
  getDataSource: vi.fn(),
  createDataSource: vi.fn(),
  updateDataSource: vi.fn(),
  deleteDataSource: vi.fn(),
  uploadDataSourceFile: vi.fn(),
  listRawData: vi.fn(),
  structureRawData: vi.fn(),
}))
vi.mock('../../hooks/useTaskStream', () => ({
  useTaskStream: vi.fn(() => ({ connected: false })),
}))

const RUNNING_TASK = {
  id: '12345678-abcd-efgh',
  task_type: 'clean',
  status: 'running',
  progress: 45,
  created_at: '2026-10-24T10:00:00Z',
}
const FAILED_TASK = {
  id: 'failed00-abcd-efgh',
  task_type: 'clean',
  status: 'failed',
  progress: 20,
  created_at: '2026-10-24T09:00:00Z',
}
const CLEANED_ITEM = {
  id: 'cd-1',
  dialogue_id: 'dlg-1',
  timestamp: '2026-10-24T10:30:00Z',
  user_message: '如何退款？',
  ai_response: '7 天内可无理由退款。',
  quality_score: 88,
  issues: [],
  review_status: 'pending',
  metadata: null,
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <DataCleaning />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('DataCleaningPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    useDatasourceStore.setState({ currentId: 'ds-1' })
    listTasks.mockResolvedValue({
      items: [RUNNING_TASK, FAILED_TASK],
      pagination: { page: 1, limit: 20, total: 2, pages: 1 },
    })
    listCleanedData.mockResolvedValue({
      items: [CLEANED_ITEM],
      pagination: { page: 1, limit: 10, total: 1, pages: 1 },
    })
    listDataSources.mockResolvedValue({
      items: [{ id: 'ds-1', name: '客服1月' }],
      pagination: { total: 1 },
    })
    cancelTask.mockResolvedValue({ status: 'cancelled' })
    retryTask.mockResolvedValue({ status: 'pending' })
    inspectDatasourceColumns.mockResolvedValue({
      filename: null,
      format: null,
      columns: [],
      suggested_mapping: {},
      sample_rows: [],
      total_rows: 0,
      structured: false,
    })
    reviewCleanedData.mockResolvedValue({ ...CLEANED_ITEM, review_status: 'approved' })
    batchReviewCleanedData.mockResolvedValue({ updated_count: 1, review_status: 'approved' })
    batchReviewCleanedDataByFilter.mockResolvedValue({
      updated_count: 2,
      review_status: 'approved',
    })
    getCleanedDataReviewSummary.mockResolvedValue({
      total: 10,
      pending: 6,
      approved: 3,
      discarded: 1,
      triage: { green: 5, gray: 3, red: 2 },
      triage_pending: { green: 3, gray: 2, red: 1 },
    })
    // 无音视频文件时「转写文件」面板不渲染，避免影响既有断言
    listRawData.mockResolvedValue({ items: [] })
  })

  afterEach(() => {
    useDatasourceStore.setState({ currentId: null })
    localStorage.clear()
  })

  it('渲染 Tabs、任务与清洗结果', async () => {
    renderPage()

    expect(await screen.findByRole('heading', { name: '数据清洗' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: '全部' })).toBeInTheDocument()
    expect(await screen.findByText('12345678')).toBeInTheDocument()
    expect(screen.getAllByText('进行中').length).toBeGreaterThan(0)
    expect(await screen.findByText('如何退款？')).toBeInTheDocument()
    expect(screen.getByText('88.0')).toBeInTheDocument()
  })

  it('取消进行中的任务', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('12345678')

    await user.click(screen.getByRole('button', { name: '取消' }))

    await waitFor(() => expect(cancelTask).toHaveBeenCalledWith(RUNNING_TASK.id, expect.anything()))
  })

  it('重试失败任务', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('failed00')

    await user.click(screen.getByRole('button', { name: '重试' }))

    await waitFor(() => expect(retryTask).toHaveBeenCalledWith(FAILED_TASK.id, expect.anything()))
  })

  it('切换状态 Tab 重新查询', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('12345678')

    await user.click(screen.getByRole('tab', { name: '失败' }))

    await waitFor(() =>
      expect(listTasks).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: 'failed', task_type: 'clean' })
      )
    )
  })

  it('未选择数据源时展示 CTA，并禁用新建清洗任务', async () => {
    useDatasourceStore.setState({ currentId: null })
    renderPage()

    expect(await screen.findByText('尚未选择数据源')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '新建数据源' })).toHaveAttribute(
      'href',
      '/data-sources?action=create'
    )
    expect(screen.getByRole('link', { name: '去数据源管理' })).toHaveAttribute(
      'href',
      '/data-sources'
    )
    expect(screen.getByRole('button', { name: '新建清洗任务' })).toBeDisabled()
    expect(listCleanedData).not.toHaveBeenCalled()
  })

  it('数据源 404 时清理本地选中项并展示引导', async () => {
    useDatasourceStore.setState({ currentId: 'ds-deleted' })
    listCleanedData.mockRejectedValue({ status: 404, code: 'NOT_FOUND' })
    renderPage()

    await waitFor(() => expect(useDatasourceStore.getState().currentId).toBeNull())
    expect(await screen.findByText('尚未选择数据源')).toBeInTheDocument()
  })

  it('点击查看打开清洗结果详情', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('如何退款？')

    await user.click(screen.getByRole('button', { name: '查看' }))

    expect(await screen.findByRole('dialog', { name: '清洗结果详情' })).toBeInTheDocument()
  })

  it('打开新建清洗任务弹窗', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('12345678')

    await user.click(screen.getByRole('button', { name: '新建清洗任务' }))

    expect(await screen.findByRole('dialog', { name: '新建清洗任务' })).toBeInTheDocument()
    expect(await screen.findByText('客服1月')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '启动清洗' })).toBeEnabled()
  })

  it('清洗任务 completed 后自动刷新结果', async () => {
    let calls = 0
    listCleanedData.mockReset()
    listCleanedData.mockImplementation(() => {
      calls += 1
      return Promise.resolve(
        calls === 1
          ? { items: [], pagination: { page: 1, limit: 10, total: 0, pages: 0 } }
          : { items: [CLEANED_ITEM], pagination: { page: 1, limit: 10, total: 1, pages: 1 } }
      )
    })

    renderPage()
    expect(await screen.findByText('当前筛选条件下暂无清洗结果')).toBeInTheDocument()

    const { onTasks } = useTaskStream.mock.calls.at(-1)[1]
    act(() => {
      onTasks({
        items: [{ id: 't-clean', task_type: 'clean', status: 'completed' }],
      })
    })

    expect(await screen.findByText('如何退款？')).toBeInTheDocument()
  })

  it('支持勾选清洗结果并批量通过、打开抽屉单条复核', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('如何退款？')

    await user.click(screen.getByRole('checkbox', { name: '选择 cd-1' }))
    expect(screen.getByText(/已选择/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '取消选择' }))
    expect(screen.queryByText(/已选择/)).toBeNull()

    await user.click(screen.getByRole('checkbox', { name: '选择 cd-1' }))
    await user.click(screen.getByRole('button', { name: '批量通过' }))

    await waitFor(() =>
      expect(batchReviewCleanedData).toHaveBeenCalledWith('ds-1', {
        ids: ['cd-1'],
        review_status: 'approved',
      })
    )

    await user.click(screen.getByRole('button', { name: '查看' }))
    expect(await screen.findByRole('dialog', { name: '清洗结果详情' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '标记通过' }))
    await waitFor(() =>
      expect(reviewCleanedData).toHaveBeenCalledWith(
        'ds-1',
        'cd-1',
        expect.objectContaining({ review_status: 'approved' })
      )
    )
  })

  it('展示三区分流卡片、支持行内一键通过与进入连续快筛', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('如何退款？')

    expect(await screen.findByText(/人工复核进度：4 \/ 10/)).toBeInTheDocument()
    expect(screen.getByText('绿区 · 建议通过')).toBeInTheDocument()
    expect(screen.getByText('灰区 · 重点复核')).toBeInTheDocument()
    expect(screen.getByText('红区 · 建议丢弃')).toBeInTheDocument()

    // 点击聚焦灰区待审
    await user.click(screen.getByRole('button', { name: '聚焦灰区待审' }))
    await waitFor(() =>
      expect(listCleanedData).toHaveBeenLastCalledWith(
        'ds-1',
        expect.objectContaining({ triage_zone: 'gray', review_status: 'pending' })
      )
    )

    // 行内一键通过 & 丢弃
    await user.click(screen.getByRole('button', { name: '通过' }))
    await waitFor(() =>
      expect(reviewCleanedData).toHaveBeenCalledWith('ds-1', 'cd-1', {
        review_status: 'approved',
      })
    )
    await user.click(screen.getByRole('button', { name: '丢弃' }))
    await waitFor(() =>
      expect(reviewCleanedData).toHaveBeenCalledWith('ds-1', 'cd-1', {
        review_status: 'discarded',
      })
    )

    // 一键通过绿区待审 & 一键丢弃红区待审（Popconfirm 二次确认）
    await user.click(screen.getByRole('button', { name: '一键通过待审' }))
    await user.click(await screen.findByRole('button', { name: '确认全部通过' }))
    await waitFor(() =>
      expect(batchReviewCleanedDataByFilter).toHaveBeenCalledWith(
        'ds-1',
        expect.objectContaining({
          review_status: 'approved',
          triage_zone: 'green',
          current_review_status: 'pending',
        })
      )
    )

    await user.click(screen.getByRole('button', { name: '一键丢弃待审' }))
    await user.click(await screen.findByRole('button', { name: '确认全部丢弃' }))
    await waitFor(() =>
      expect(batchReviewCleanedDataByFilter).toHaveBeenCalledWith(
        'ds-1',
        expect.objectContaining({
          review_status: 'discarded',
          triage_zone: 'red',
          current_review_status: 'pending',
        })
      )
    )

    // 关键词搜索 + 筛选结果全部通过
    const searchInput = screen.getByRole('textbox', { name: '搜索清洗结果' })
    await user.type(searchInput, '退款')
    await waitFor(() =>
      expect(listCleanedData).toHaveBeenLastCalledWith(
        'ds-1',
        expect.objectContaining({ search: '退款' })
      )
    )

    await user.click(screen.getByRole('button', { name: '筛选结果全部通过' }))
    await user.click(await screen.findByRole('button', { name: '确认全部通过' }))
    await waitFor(() =>
      expect(batchReviewCleanedDataByFilter).toHaveBeenLastCalledWith(
        'ds-1',
        expect.objectContaining({ review_status: 'approved', search: '退款' })
      )
    )

    // 进入连续快筛
    await user.click(screen.getByRole('button', { name: '进入连续快筛' }))
    expect(await screen.findByRole('dialog', { name: /人工连续快筛/ })).toBeInTheDocument()
  })
})
