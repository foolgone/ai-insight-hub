import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import RagEvaluationDetail from './Detail'
import { useAuthStore } from '../../stores/authStore'
import {
  cancelRagEvaluation,
  getRagEvaluation,
  listDatasetItems,
  listRagCaseReviews,
  listRagEvaluationFailures,
  listRagEvaluationResults,
  rerunRagBadcases,
  retryRagEvaluation,
  upsertRagCaseReview,
} from '../../api/ragEvaluations'

vi.mock('../../api/ragEvaluations', () => ({
  getRagEvaluation: vi.fn(),
  listRagEvaluationResults: vi.fn(),
  listRagEvaluationFailures: vi.fn(),
  listDatasetItems: vi.fn(),
  listRagCaseReviews: vi.fn(),
  upsertRagCaseReview: vi.fn(),
  rerunRagBadcases: vi.fn(),
  retryRagEvaluation: vi.fn(),
  cancelRagEvaluation: vi.fn(),
}))

const RUN = {
  id: 'run-1',
  dataset_id: 'ds-1',
  dataset_name: '售后政策评测集',
  dataset_version_id: 'version-1',
  execution_mode: 'query',
  adapter: 'mock',
  total_items: 2,
  evaluated_items: 1,
  invalid_items: 1,
  failed_items: 0,
  skipped_items: 0,
  unprocessed_items: 0,
  completed_items: 2,
  status: 'completed',
  error_message: null,
  created_at: '2026-11-24T10:00:00Z',
  completed_at: '2026-11-24T10:02:00Z',
  aggregate: {
    metrics: {
      hit_rate: { mean: 0.85, evaluated: 2, invalid: 0, failed: 0, skipped: 0, coverage: 1.0 },
      faithfulness: { mean: 0.75, evaluated: 1, invalid: 1, failed: 0, skipped: 0, coverage: 0.5 },
      answer_correctness: {
        mean: 0.9,
        evaluated: 1,
        invalid: 0,
        failed: 0,
        skipped: 0,
        coverage: 0.5,
      },
      answer_relevancy: {
        mean: 0.8,
        evaluated: 1,
        invalid: 0,
        failed: 0,
        skipped: 0,
        coverage: 0.5,
      },
    },
  },
}

const RESULTS = [
  {
    id: 'r1',
    dataset_item_id: 'item-1',
    trace_id: 'trace-1',
    metric_name: 'faithfulness',
    status: 'evaluated',
    score: 1,
    details: {},
  },
  {
    id: 'r2',
    dataset_item_id: 'item-1',
    trace_id: 'trace-1',
    metric_name: 'answer_correctness',
    status: 'evaluated',
    score: 0.9,
    details: {},
  },
  {
    id: 'r3',
    dataset_item_id: 'item-2',
    trace_id: 'trace-2',
    metric_name: 'faithfulness',
    status: 'invalid',
    invalid_reason: 'contract_violation',
    details: {},
  },
]

const FAILURES = [
  {
    id: 'r3',
    dataset_item_id: 'item-2',
    metric_name: 'faithfulness',
    status: 'invalid',
    invalid_reason: 'contract_violation',
  },
]

const ITEMS = [
  { id: 'item-1', item_key: 'Q01', query: '第 10 天还能无理由退款吗？' },
  { id: 'item-2', item_key: 'Q02', query: '运费谁承担？' },
]

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/rag-evaluations/run-1']}>
        <Routes>
          <Route path="/rag-evaluations/:runId" element={<RagEvaluationDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('RagEvaluationDetail', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAuthStore.setState({ user: { id: 'u1', role: 'admin', name: 'T' } })
    getRagEvaluation.mockResolvedValue(RUN)
    listRagEvaluationResults.mockResolvedValue({ items: RESULTS })
    listRagEvaluationFailures.mockResolvedValue({ items: FAILURES })
    listDatasetItems.mockResolvedValue({ items: ITEMS })
    listRagCaseReviews.mockResolvedValue({
      items: [],
      summary: { total_reviewed: 0, passed: 0, failed: 0, pending: 0, by_root_cause: {} },
    })
    upsertRagCaseReview.mockResolvedValue({
      id: 'rev-1',
      dataset_item_id: 'item-1',
      verdict: 'fail',
      root_cause: 'kb_gap',
    })
  })

  afterEach(() => {
    useAuthStore.setState({ user: null })
  })

  it('展示指标、样本进度、known issues、case 与报告入口', async () => {
    renderPage()

    expect(await screen.findByText('评测 Run 详情')).toBeInTheDocument()
    expect(screen.getByText(/售后政策评测集/)).toBeInTheDocument()
    expect(screen.getByRole('note', { name: '评测 Beta 与已知限制' })).toBeInTheDocument()
    expect(screen.getByText('Known issues')).toBeInTheDocument()
    expect(screen.getByText('invalid 结果')).toBeInTheDocument()
    expect(screen.getByText('评测参数快照')).toBeInTheDocument()
    expect(screen.getByText('检索层指标')).toBeInTheDocument()
    expect(screen.getByText('生成层指标（LLM Judge）')).toBeInTheDocument()
    expect(screen.getAllByText('命中率').length).toBeGreaterThan(0)
    expect(screen.getAllByText('忠实度').length).toBeGreaterThan(0)
    expect(screen.getAllByText('答案正确性').length).toBeGreaterThan(0)
    expect(screen.getAllByText('答案相关性').length).toBeGreaterThan(0)
    expect(screen.getByText(/Top-K 检索结果中是否至少命中 1 条参考证据/)).toBeInTheDocument()
    expect(screen.getByText('0.850')).toBeInTheDocument()
    expect(screen.getByText('0.750')).toBeInTheDocument()
    expect(screen.getByText('0.900')).toBeInTheDocument()
    expect(await screen.findByText('Q01')).toBeInTheDocument()
    expect(await screen.findByText('Q02')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '去报告中心' })).toHaveAttribute('href', '/reports')
    expect(screen.getAllByRole('link', { name: '查看 Case' })[0]).toHaveAttribute(
      'href',
      '/rag-evaluations/run-1/cases/item-1'
    )
    expect(screen.getAllByRole('link', { name: '调试' })[0]).toHaveAttribute(
      'href',
      '/rag-evaluations/playground?run_id=run-1&item_id=item-1'
    )
    expect(screen.getAllByText(/输出契约不合法/).length).toBeGreaterThan(0)
  })

  it('Run 不存在时给出返回入口', async () => {
    getRagEvaluation.mockResolvedValue(null)
    renderPage()
    expect(await screen.findByText('未找到评测 Run')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '返回 Run 列表' })).toHaveAttribute(
      'href',
      '/rag-evaluations'
    )
  })

  it('失败 Run 可确认重试并展示新 Run 链接；viewer 隐藏按钮', async () => {
    const user = userEvent.setup()
    getRagEvaluation.mockResolvedValue({ ...RUN, status: 'failed', failed_items: 2 })
    retryRagEvaluation.mockResolvedValue({
      run_id: 'run-retry-2',
      task_id: 'task-retry-2',
      status: 'pending',
    })

    const { unmount } = renderPage()
    await screen.findByText('评测 Run 详情')

    await user.click(screen.getByRole('button', { name: '重试失败样本' }))
    await user.click(await screen.findByRole('button', { name: '确认重试' }))

    await waitFor(() => expect(retryRagEvaluation).toHaveBeenCalledWith('run-1'))
    expect(await screen.findByRole('status')).toHaveTextContent('已创建重试 Run')
    expect(screen.getByRole('link', { name: '查看新 Run' })).toHaveAttribute(
      'href',
      '/rag-evaluations/run-retry-2'
    )

    unmount()
    useAuthStore.setState({ user: { id: 'u2', role: 'viewer', name: 'V' } })
    renderPage()
    await screen.findByText('评测 Run 详情')
    expect(screen.queryByRole('button', { name: '重试失败样本' })).toBeNull()
  })

  it('运行中 Run 可确认取消评测', async () => {
    const user = userEvent.setup()
    getRagEvaluation.mockResolvedValue({ ...RUN, status: 'running' })
    cancelRagEvaluation.mockResolvedValue({ ...RUN, status: 'cancelled' })

    renderPage()
    await screen.findByText('评测 Run 详情')

    await user.click(screen.getByRole('button', { name: '取消评测' }))
    await user.click(await screen.findByRole('button', { name: '确认取消' }))

    await waitFor(() => expect(cancelRagEvaluation).toHaveBeenCalledWith('run-1'))
    expect(await screen.findByRole('status')).toHaveTextContent('已取消')
  })

  it('展示门禁汇总、支持按门禁筛选并打开 Badcase 连续快筛', async () => {
    const user = userEvent.setup()
    renderPage()

    expect(await screen.findByText('验收门禁与 Badcase 归因')).toBeInTheDocument()
    await user.click(screen.getByRole('combobox', { name: '按门禁筛选 Case' }))
    await user.click(screen.getByRole('option', { name: '仅看 Badcase（未达门禁）' }))
    expect(screen.getByText('Q02')).toBeInTheDocument()
    expect(screen.queryByText('Q01')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Badcase 连续快筛' }))
    expect(await screen.findByText(/Badcase 连续快筛（1 \//)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '确认 Badcase (F)' }))
    await waitFor(() =>
      expect(upsertRagCaseReview).toHaveBeenCalledWith('run-1', 'item-2', {
        verdict: 'fail',
        root_cause: 'other',
        note: null,
      })
    )
  })

  it('支持在验收门禁卡片调参发起 Badcase 专项回归并跳转对比', async () => {
    const user = userEvent.setup()
    rerunRagBadcases.mockResolvedValue({
      run_id: 'run-badcase-1',
      task_id: 'task-badcase-1',
      status: 'pending',
    })
    renderPage()

    const rerunBtn = await screen.findByRole('button', { name: 'Badcase 专项回归' })
    await user.click(rerunBtn)
    expect(await screen.findByRole('dialog', { name: /Badcase 专项回归/ })).toBeInTheDocument()

    await user.click(screen.getByRole('combobox', { name: '选择 Badcase 筛选范围' }))
    await user.click(await screen.findByRole('option', { name: /仅门禁未达标样本/ }))
    await user.click(screen.getByRole('combobox', { name: '选择检索策略' }))
    await user.click(await screen.getByRole('option', { name: /纯向量检索/ }))
    await user.click(screen.getByRole('combobox', { name: '选择 Prompt 模板' }))
    await user.click(await screen.findByRole('option', { name: /简明客服回复/ }))

    const topKInput = screen.getByLabelText('top_k')
    await user.clear(topKInput)
    await user.type(topKInput, '10')
    await user.click(screen.getByRole('button', { name: /发起专项回归/ }))

    await waitFor(() =>
      expect(rerunRagBadcases).toHaveBeenCalledWith(
        'run-1',
        expect.objectContaining({
          scope: 'gate_failed',
          retrieval_mode: 'vector',
          prompt_template: 'concise_cs',
          top_k: 10,
        })
      )
    )
    expect(await screen.findByRole('status')).toHaveTextContent('已创建 Badcase 专项回归 Run')
    expect(screen.getByRole('link', { name: '查看新 Run' })).toHaveAttribute(
      'href',
      '/rag-evaluations/run-badcase-1'
    )
    expect(screen.getByRole('link', { name: '对比修复率' })).toHaveAttribute(
      'href',
      '/rag-evaluations/compare?base=run-1&target=run-badcase-1'
    )
  })

  it('支持打开指标说明抽屉查看计算口径', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('评测 Run 详情')

    await user.click(screen.getByRole('button', { name: '指标说明' }))
    const dialog = await screen.findByRole('dialog', { name: 'RAG 评测指标说明' })
    expect(dialog).toBeInTheDocument()
    expect(dialog).toHaveTextContent('首位命中排名倒数')
  })

  it('展示 Judge 缓存命中徽章与显式关闭缓存提示', async () => {
    getRagEvaluation.mockResolvedValue({
      ...RUN,
      aggregate: {
        ...RUN.aggregate,
        judge_cache: { enabled: true, hits: 3, misses: 2, hit_rate: 0.6 },
      },
    })
    const { unmount } = renderPage()
    expect(await screen.findByText('缓存命中 3/5')).toBeInTheDocument()
    unmount()

    getRagEvaluation.mockResolvedValue({
      ...RUN,
      config_snapshot: { ...(RUN.config_snapshot || {}), use_judge_cache: false },
      aggregate: {
        ...RUN.aggregate,
        judge_cache: { enabled: false, hits: 0, misses: 5, hit_rate: 0 },
      },
    })
    renderPage()
    expect(await screen.findByText('已关闭 Judge 缓存')).toBeInTheDocument()
  })
})
