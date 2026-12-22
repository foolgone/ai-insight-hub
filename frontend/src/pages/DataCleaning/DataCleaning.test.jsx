import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import DataCleaning from './index'
import { cancelTask, listTasks, retryTask } from '../../api/tasks'
import { getCleanedDataReviewSummary, inspectDatasourceColumns } from '../../api/cleaning'
import { listDataSources, listRawData } from '../../api/datasources'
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
const COMPLETED_TASK = {
  id: 'done0000-abcd-efgh',
  task_type: 'clean',
  status: 'completed',
  progress: 100,
  created_at: '2026-10-24T09:30:00Z',
}
const FAILED_TASK = {
  id: 'failed00-abcd-efgh',
  task_type: 'clean',
  status: 'failed',
  progress: 20,
  created_at: '2026-10-24T09:00:00Z',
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
      items: [RUNNING_TASK, COMPLETED_TASK, FAILED_TASK],
      pagination: { page: 1, limit: 20, total: 3, pages: 1 },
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
    getCleanedDataReviewSummary.mockResolvedValue({
      total: 10,
      pending: 6,
      approved: 3,
      discarded: 1,
      triage: { green: 5, gray: 3, red: 2 },
      triage_pending: { green: 3, gray: 2, red: 1 },
    })
    listRawData.mockResolvedValue({ items: [] })
  })

  afterEach(() => {
    useDatasourceStore.setState({ currentId: null })
    localStorage.clear()
  })

  it('渲染 Tabs、任务列表与独立人工筛选页入口', async () => {
    renderPage()

    expect(await screen.findByRole('heading', { name: '数据清洗' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: '全部' })).toBeInTheDocument()
    expect(await screen.findByText('12345678')).toBeInTheDocument()
    expect(screen.getAllByText('进行中').length).toBeGreaterThan(0)
    expect(screen.getByRole('link', { name: '清洗结果筛选' })).toHaveAttribute(
      'href',
      '/data-cleaning/review'
    )
    expect(screen.getByRole('link', { name: '查看结果' })).toHaveAttribute(
      'href',
      '/data-cleaning/review'
    )
    expect(await screen.findByText(/人工筛选进度：/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '前往清洗结果与人工筛选' })).toHaveAttribute(
      'href',
      '/data-cleaning/review'
    )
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
  })

  it('数据源 404 时清理本地选中项并展示引导', async () => {
    useDatasourceStore.setState({ currentId: 'ds-deleted' })
    getCleanedDataReviewSummary.mockRejectedValue({ status: 404, code: 'NOT_FOUND' })
    renderPage()

    await waitFor(() => expect(useDatasourceStore.getState().currentId).toBeNull())
    expect(await screen.findByText('尚未选择数据源')).toBeInTheDocument()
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
})
