import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import RagEvaluations from './index'
import { useAuthStore } from '../../stores/authStore'
import {
  cancelRagEvaluation,
  createRagEvaluation,
  getDatasetVersionPreflight,
  listDatasetVersions,
  listDatasets,
  listRagEvaluations,
  retryRagEvaluation,
} from '../../api/ragEvaluations'

vi.mock('../../api/ragEvaluations', () => ({
  listRagEvaluations: vi.fn(),
  listRagEvaluationResults: vi.fn(),
  listRagEvaluationFailures: vi.fn(),
  createRagEvaluation: vi.fn(),
  retryRagEvaluation: vi.fn(),
  cancelRagEvaluation: vi.fn(),
  listDatasets: vi.fn(),
  listDatasetVersions: vi.fn(),
  getDatasetVersionPreflight: vi.fn(),
}))
vi.mock('../../api/qaDatasets', () => ({
  listQaDatasets: vi.fn().mockResolvedValue({ items: [], pagination: { total: 0 } }),
}))

const RUN = {
  id: 'run-1',
  dataset_name: '售后政策评测集',
  dataset_version_id: 'version-12345678',
  execution_mode: 'query',
  adapter: 'mock',
  total_items: 10,
  evaluated_items: 7,
  invalid_items: 2,
  failed_items: 1,
  skipped_items: 0,
  unprocessed_items: 0,
  completed_items: 10,
  status: 'completed',
  created_at: '2026-11-24T10:00:00Z',
  completed_at: '2026-11-24T10:02:00Z',
  aggregate: {
    metrics: {
      faithfulness: { mean: 0.75, evaluated: 7, invalid: 1, failed: 0, skipped: 0 },
      answer_correctness: { mean: 0.9, evaluated: 7, invalid: 0, failed: 0, skipped: 0 },
      answer_relevancy: { mean: null, evaluated: 0, invalid: 1, failed: 0, skipped: 0 },
    },
  },
}

function renderPage(route = '/rag-evaluations') {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[route]}>
        <RagEvaluations />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('RagEvaluationsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAuthStore.setState({ user: { id: 'u1', role: 'admin', name: 'T' } })
    listRagEvaluations.mockResolvedValue({
      items: [RUN],
      pagination: { page: 1, limit: 10, total: 1, pages: 1 },
    })
    listDatasets.mockResolvedValue({ items: [], pagination: { total: 0 } })
    listDatasetVersions.mockResolvedValue([])
    getDatasetVersionPreflight.mockResolvedValue({
      total_items: 2,
      by_split: { train: 0, valid: 0, test: 2 },
      with_gold_answer: { train: 0, valid: 0, test: 2 },
      with_gold_evidence: { train: 0, valid: 0, test: 1 },
      categories: ['售后'],
    })
  })

  afterEach(() => {
    vi.clearAllMocks()
    useAuthStore.setState({ user: null })
  })

  it('展示 Beta 提示、Run 行、F/C/R 与 invalid 计数', async () => {
    renderPage()

    expect(await screen.findByRole('heading', { name: 'RAG 评测' })).toBeInTheDocument()
    expect(screen.getByRole('note', { name: '评测 Beta 与已知限制' })).toBeInTheDocument()
    expect(await screen.findByText('售后政策评测集')).toBeInTheDocument()
    expect(screen.getByText('已完成')).toBeInTheDocument()
    expect(screen.getByText('invalid 2')).toBeInTheDocument()
    expect(screen.getByText('failed 1')).toBeInTheDocument()
    expect(screen.getByText('0.75')).toBeInTheDocument()
    expect(screen.getByText('0.90')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '查看详情' })).toHaveAttribute(
      'href',
      '/rag-evaluations/run-1'
    )
  })

  it('打开新建评测弹窗并提示无数据集', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByRole('heading', { name: 'RAG 评测' })

    await user.click(screen.getByRole('button', { name: '新建评测' }))

    expect(await screen.findByRole('dialog', { name: '新建 RAG 评测' })).toBeInTheDocument()
    expect(await screen.findByText(/还没有已发布的数据集版本/)).toBeInTheDocument()
    expect(listDatasets).toHaveBeenCalled()
  })

  it('从数据集页带版本参数打开并提交不同 top_k', async () => {
    const user = userEvent.setup()
    listDatasets.mockResolvedValue({
      items: [{ id: 'ds-1', name: '售后政策评测集' }],
      pagination: { total: 1 },
    })
    listDatasetVersions.mockResolvedValue([
      { id: 'v-1', version: 1, status: 'published', item_count: 2 },
    ])
    createRagEvaluation.mockResolvedValue({
      run_id: 'run-new',
      task_id: 'task-new',
      status: 'pending',
    })

    renderPage('/rag-evaluations?action=create&dataset_id=ds-1&dataset_version_id=v-1')

    expect(await screen.findByRole('dialog', { name: '新建 RAG 评测' })).toBeInTheDocument()
    await waitFor(() => expect(listDatasetVersions).toHaveBeenCalledWith('ds-1'))
    expect(screen.getByRole('combobox', { name: '数据集' })).toHaveTextContent('售后政策评测集')
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: '数据集版本' })).toHaveTextContent('v1')
    )

    expect(screen.getByRole('combobox', { name: '目标知识库数据源' })).toBeInTheDocument()
    expect(await screen.findByText(/前置体检（test 切片）/)).toBeInTheDocument()

    // 展开高级设置，验证检索/生成调参控件可用
    await user.click(screen.getByRole('button', { name: /生成与高级评测设置/ }))
    expect(screen.getByRole('combobox', { name: '回答生成模式' })).toBeInTheDocument()

    const topKInput = screen.getByLabelText(/top_k/)
    await user.clear(topKInput)
    await user.type(topKInput, '3')
    await user.click(screen.getByRole('button', { name: '创建并运行' }))

    await waitFor(() =>
      expect(createRagEvaluation).toHaveBeenCalledWith(
        expect.objectContaining({
          dataset_version_id: 'v-1',
          adapter: 'knowledge_base',
          top_k: 3,
          include_retrieval_metrics: true,
          retrieval_mode: 'hybrid',
          hybrid_alpha: 0.6,
        })
      )
    )
  })

  it('空列表展示 Empty', async () => {
    listRagEvaluations.mockResolvedValue({
      items: [],
      pagination: { page: 1, limit: 10, total: 0, pages: 0 },
    })
    renderPage()
    expect(await screen.findByText('还没有 RAG 评测 Run')).toBeInTheDocument()
  })

  it('有失败样本的 Run 可确认重试并展示新 Run 入口', async () => {
    const user = userEvent.setup()
    retryRagEvaluation.mockResolvedValue({
      run_id: 'run-retry-1',
      task_id: 'task-retry-1',
      status: 'pending',
    })
    renderPage()
    await screen.findByText('售后政策评测集')

    await user.click(screen.getByRole('button', { name: '重试' }))
    await user.click(await screen.findByRole('button', { name: '确认重试' }))

    await waitFor(() => expect(retryRagEvaluation).toHaveBeenCalledWith('run-1'))
    expect(await screen.findByRole('status')).toHaveTextContent('已创建重试 Run')
    expect(screen.getByRole('link', { name: '查看新 Run' })).toHaveAttribute(
      'href',
      '/rag-evaluations/run-retry-1'
    )
  })

  it('运行中的 Run 可确认取消；viewer 只读角色隐藏操作按钮', async () => {
    const user = userEvent.setup()
    listRagEvaluations.mockResolvedValue({
      items: [{ ...RUN, id: 'run-running', status: 'running', failed_items: 0 }],
      pagination: { page: 1, limit: 10, total: 1, pages: 1 },
    })
    cancelRagEvaluation.mockResolvedValue({ ...RUN, id: 'run-running', status: 'cancelled' })

    const { unmount } = renderPage()
    await screen.findByText('售后政策评测集')

    await user.click(screen.getByRole('button', { name: '取消' }))
    await user.click(await screen.findByRole('button', { name: '确认取消' }))

    await waitFor(() => expect(cancelRagEvaluation).toHaveBeenCalledWith('run-running'))
    expect(await screen.findByRole('status')).toHaveTextContent('已取消')

    unmount()
    useAuthStore.setState({ user: { id: 'u2', role: 'viewer', name: 'V' } })
    renderPage()
    await screen.findByText('售后政策评测集')
    expect(screen.queryByRole('button', { name: '取消' })).toBeNull()
    expect(screen.queryByRole('button', { name: '重试' })).toBeNull()
  })

  it('重试失败时展示可读错误', async () => {
    const user = userEvent.setup()
    retryRagEvaluation.mockRejectedValue({ message: '该评测已存在重试运行' })
    renderPage()
    await screen.findByText('售后政策评测集')

    await user.click(screen.getByRole('button', { name: '重试' }))
    await user.click(await screen.findByRole('button', { name: '确认重试' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('该评测已存在重试运行')
  })

  it('支持按数据集与模式筛选并一键重置', async () => {
    const user = userEvent.setup()
    const { listQaDatasets } = await import('../../api/qaDatasets')
    listQaDatasets.mockResolvedValue({
      items: [{ id: 'ds-1', name: '售后政策评测集' }],
      pagination: { total: 1 },
    })

    renderPage()
    await screen.findByText('售后政策评测集')

    await user.click(screen.getByRole('combobox', { name: /按数据集筛选/ }))
    await user.click(await screen.findByRole('option', { name: '售后政策评测集' }))
    await waitFor(() =>
      expect(listRagEvaluations).toHaveBeenLastCalledWith(
        expect.objectContaining({ dataset_id: 'ds-1' })
      )
    )

    await user.click(screen.getByRole('combobox', { name: /按评测模式筛选/ }))
    await user.click(await screen.findByRole('option', { name: /仅检索/ }))
    await waitFor(() =>
      expect(listRagEvaluations).toHaveBeenLastCalledWith(
        expect.objectContaining({ execution_mode: 'retrieve' })
      )
    )

    await user.click(screen.getByRole('button', { name: '重置筛选' }))
    await waitFor(() => expect(listRagEvaluations).toHaveBeenLastCalledWith({ page: 1, limit: 10 }))
  })
})
