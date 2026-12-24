import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import ObservabilityPage from './index'
import { useAuthStore } from '../../stores/authStore'
import {
  getObservabilityOverview,
  getObservabilityTraceDetail,
  listObservabilityTraces,
  promoteTraceToDatasetItem,
} from '../../api/observability'
import { getRagTrace, listDatasetVersions, listDatasets } from '../../api/ragEvaluations'

vi.mock('../../api/observability', () => ({
  getObservabilityOverview: vi.fn(),
  listObservabilityTraces: vi.fn(),
  getObservabilityTraceDetail: vi.fn(),
  promoteTraceToDatasetItem: vi.fn(),
}))
vi.mock('../../api/ragEvaluations', () => ({
  listDatasets: vi.fn(),
  listDatasetVersions: vi.fn(),
  getRagTrace: vi.fn(),
}))

const OVERVIEW = {
  hours: 24,
  latency_scope: 'agent',
  total_spans: 15,
  trace_count: 2,
  scoped_calls: 13,
  scoped_errors: 1,
  success_rate: 0.9231,
  p50_duration_ms: 210,
  p95_duration_ms: 950,
  avg_duration_ms: 260,
  input_tokens: 1200,
  output_tokens: 450,
  cost_usd: 0.0125,
  by_agent: [
    {
      agent_name: 'rag_judge',
      calls: 13,
      errors: 1,
      p50_duration_ms: 210,
      p95_duration_ms: 950,
      total_tokens: 1650,
      cost_usd: 0.0125,
    },
  ],
  series: [],
}

const TRACE_LIST = {
  items: [
    {
      trace_id: '11111111-1111-1111-1111-111111111111',
      root_span_id: 'root-1',
      name: 'rag_evaluation.run',
      span_kind: 'workflow',
      agent_name: 'rag_evaluation',
      model: null,
      status: 'error',
      task_id: '22222222-2222-2222-2222-222222222222',
      rag_trace_id: 'rag-trace-1',
      has_rag: true,
      started_at: '2026-12-07T10:00:00Z',
      ended_at: '2026-12-07T10:00:10Z',
      duration_ms: 10000,
      span_count: 14,
      error_count: 1,
      input_tokens: 1200,
      output_tokens: 450,
      cost_usd: 0.0125,
    },
  ],
  pagination: { page: 1, limit: 20, total: 1, pages: 1 },
}

const TRACE_DETAIL = {
  trace_id: '11111111-1111-1111-1111-111111111111',
  span_count: 13,
  error_count: 1,
  total_duration_ms: 10000,
  input_tokens: 1200,
  output_tokens: 450,
  cost_usd: 0.0125,
  root_span: {
    id: 's0',
    trace_id: '11111111-1111-1111-1111-111111111111',
    span_id: 'root-1',
    parent_span_id: null,
    span_kind: 'workflow',
    name: 'rag_evaluation.run',
    agent_name: 'rag_evaluation',
    status: 'ok',
    started_at: '2026-12-07T10:00:00Z',
    ended_at: '2026-12-07T10:00:10Z',
    duration_ms: 10000,
    input_tokens: 0,
    output_tokens: 0,
    cost_usd: 0,
    attributes: {},
    payload_captured: false,
    payload_truncated: false,
  },
  spans: [
    {
      id: 's0',
      trace_id: '11111111-1111-1111-1111-111111111111',
      span_id: 'root-1',
      parent_span_id: null,
      span_kind: 'workflow',
      name: 'rag_evaluation.run',
      agent_name: 'rag_evaluation',
      status: 'ok',
      started_at: '2026-12-07T10:00:00Z',
      ended_at: '2026-12-07T10:00:10Z',
      duration_ms: 10000,
      input_tokens: 0,
      output_tokens: 0,
      cost_usd: 0,
      attributes: {},
      payload_captured: false,
      payload_truncated: false,
    },
    ...Array.from({ length: 11 }, (_, idx) => ({
      id: `ok-${idx}`,
      trace_id: '11111111-1111-1111-1111-111111111111',
      span_id: `ok-${idx}`,
      parent_span_id: 'root-1',
      span_kind: 'agent',
      name: 'cleaning.invoke',
      agent_name: 'cleaning',
      status: 'ok',
      started_at: `2026-12-07T10:00:0${idx % 9}Z`,
      ended_at: `2026-12-07T10:00:0${idx % 9}Z`,
      duration_ms: 100,
      input_tokens: 10,
      output_tokens: 5,
      cost_usd: 0.0001,
      attributes: {},
      payload_captured: false,
      payload_truncated: false,
    })),
    {
      id: 'err-rag',
      trace_id: '11111111-1111-1111-1111-111111111111',
      span_id: 'err-rag',
      parent_span_id: 'root-1',
      rag_trace_id: 'rag-trace-1',
      span_kind: 'agent',
      name: 'rag_judge.invoke',
      agent_name: 'rag_judge',
      model: 'deepseek-chat',
      status: 'error',
      started_at: '2026-12-07T10:00:08Z',
      ended_at: '2026-12-07T10:00:09Z',
      duration_ms: 420,
      input_tokens: 100,
      output_tokens: 40,
      cost_usd: 0.01,
      attributes: { 'gen_ai.system': 'openai_compatible', rag_trace_id: 'rag-trace-1' },
      input_payload: '{"query":"手机 138****5678"}',
      output_payload: '{"error":"boom"}',
      payload_captured: true,
      payload_truncated: true,
      error_type: 'RuntimeError',
      error_message: 'judge boom',
    },
  ],
}

function renderPage(initialEntry = '/observability') {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route path="/observability" element={<ObservabilityPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('ObservabilityPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAuthStore.setState({ user: { id: 'u1', role: 'admin', name: 'T' } })
    getObservabilityOverview.mockResolvedValue(OVERVIEW)
    listObservabilityTraces.mockResolvedValue(TRACE_LIST)
    getObservabilityTraceDetail.mockResolvedValue(TRACE_DETAIL)
    listDatasets.mockResolvedValue({
      items: [{ id: 'ds-1', name: '售后飞轮测试集' }],
      pagination: { total: 1 },
    })
    listDatasetVersions.mockResolvedValue([
      { id: 'v-2', version: 2, status: 'draft', item_count: 5 },
    ])
    getRagTrace.mockResolvedValue({
      id: 'rag-trace-1',
      query: '退货运费谁承担？',
      answer: '质量问题由商家承担运费',
      retrieved_contexts: [
        {
          document_id: 'doc-1',
          chunk_id: 'chunk-1',
          title: '售后规范',
          content: '商品存在质量问题退货运费由商家承担。',
          score: 0.91,
        },
      ],
    })
  })

  afterEach(() => {
    useAuthStore.setState({ user: null })
  })

  it('展示 KPI、Agent 聚合与 Trace 列表，并支持打开瀑布图与展开折叠组', async () => {
    const user = userEvent.setup()
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Agent 监控与链路' })).toBeInTheDocument()
    expect(await screen.findByText(/92\.3%/)).toBeInTheDocument()
    expect(screen.getByText('rag_evaluation.run')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '查看瀑布图' }))

    expect(await screen.findByText(/链路详情 · rag_evaluation\.run/)).toBeInTheDocument()
    expect(screen.getByText('judge boom')).toBeInTheDocument()
    expect(screen.getByText('载荷超 16KB 已截断')).toBeInTheDocument()

    const collapseBtn = await screen.findByRole('button', { name: /折叠 11 条同类正常节点/ })
    await user.click(collapseBtn)
    await waitFor(() =>
      expect(screen.queryByText(/折叠 11 条同类正常节点/)).not.toBeInTheDocument()
    )
  })

  it('携带 ?rag_trace_id= 深链参数时自动反查并打开对应瀑布图抽屉', async () => {
    const user = userEvent.setup()
    renderPage('/observability?rag_trace_id=rag-trace-1')

    await waitFor(() =>
      expect(listObservabilityTraces).toHaveBeenCalledWith(
        expect.objectContaining({ rag_trace_id: 'rag-trace-1' })
      )
    )
    expect(await screen.findByText('目标 Case')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '关闭' }))
    await user.click(screen.getByRole('button', { name: '清除定位参数' }))
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: '清除定位参数' })).not.toBeInTheDocument()
    )
  })

  it('支持切换时间窗、统计口径、多维筛选、刷新与分页', async () => {
    const user = userEvent.setup()
    listObservabilityTraces.mockResolvedValue({
      ...TRACE_LIST,
      pagination: { page: 1, limit: 20, total: 40, pages: 2 },
    })
    renderPage()
    await screen.findByRole('heading', { name: 'Agent 监控与链路' })

    await user.click(screen.getByRole('combobox', { name: '统计时间窗' }))
    await user.click(screen.getByRole('option', { name: '近 7 天' }))
    await user.click(screen.getByRole('combobox', { name: '延迟统计口径' }))
    await user.click(screen.getByRole('option', { name: 'LLM 底层节点' }))
    await waitFor(() =>
      expect(getObservabilityOverview).toHaveBeenCalledWith(
        expect.objectContaining({ hours: 168, latency_scope: 'llm' })
      )
    )

    await user.click(screen.getByRole('combobox', { name: '按 Agent 筛选 Trace' }))
    await user.click(screen.getByRole('option', { name: /rag_judge/ }))
    await user.click(screen.getByRole('combobox', { name: '按状态筛选 Trace' }))
    await user.click(screen.getByRole('option', { name: /仅看错误/ }))
    await user.type(screen.getByLabelText('最小耗时毫秒'), '500')
    await user.type(screen.getByLabelText('搜索 Trace'), 'judge')
    await user.click(screen.getByRole('button', { name: '刷新' }))
    await user.click(screen.getByRole('button', { name: '第 2 页' }))

    await waitFor(() =>
      expect(listObservabilityTraces).toHaveBeenCalledWith(
        expect.objectContaining({
          page: 2,
          agent_name: 'rag_judge',
          status: 'error',
          min_duration_ms: 500,
          q: 'judge',
        })
      )
    )
  })

  it('支持在瀑布图检查器点击「加入 QA 评测集」回流 Trace 并展示强幂等反馈', async () => {
    const user = userEvent.setup()
    promoteTraceToDatasetItem
      .mockResolvedValueOnce({
        dataset_id: 'ds-1',
        version_id: 'v-2',
        version: 2,
        item_id: 'item-new',
        item_key: 'TRACE-rag-trace-1',
        created: true,
        created_draft_version: false,
        item_count: 6,
      })
      .mockResolvedValueOnce({
        dataset_id: 'ds-1',
        version_id: 'v-2',
        version: 2,
        item_id: 'item-new',
        item_key: 'TRACE-rag-trace-1',
        created: false,
        created_draft_version: false,
        item_count: 6,
      })

    renderPage()
    await user.click(await screen.findByRole('button', { name: '查看瀑布图' }))
    const promoteBtn = await screen.findByRole('button', { name: '加入 QA 评测集' })
    await user.click(promoteBtn)

    const modal = await screen.findByRole('dialog', { name: /加入 QA 评测集/ })
    expect(modal).toBeInTheDocument()
    expect(await screen.findByDisplayValue('退货运费谁承担？')).toBeInTheDocument()

    await user.click(screen.getByRole('combobox', { name: '选择数据集切片' }))
    await user.click(await screen.findByRole('option', { name: /验证集/ }))
    await user.type(screen.getByLabelText('问题分类'), '退换货')
    await user.click(screen.getByRole('checkbox', { name: '选择上下文 1' }))
    await user.click(screen.getByRole('checkbox', { name: '选择上下文 1' }))

    await user.click(screen.getByRole('button', { name: '确认加入草稿' }))
    await waitFor(() =>
      expect(promoteTraceToDatasetItem).toHaveBeenCalledWith(
        '11111111-1111-1111-1111-111111111111',
        expect.objectContaining({
          dataset_id: 'ds-1',
          version_id: 'v-2',
          rag_trace_id: 'rag-trace-1',
          split: 'valid',
          category: '退换货',
          query: '退货运费谁承担？',
          gold_evidence: [
            expect.objectContaining({
              evidence_text: '商品存在质量问题退货运费由商家承担。',
            }),
          ],
        })
      )
    )
    expect(await screen.findByRole('status')).toHaveTextContent('已回流写入草稿 v2')

    await user.click(screen.getByRole('button', { name: '确认加入草稿' }))
    expect(await screen.findByRole('status')).toHaveTextContent('已幂等跳过重复写入')
    const closeBtns = within(modal).getAllByRole('button', { name: '关闭' })
    await user.click(closeBtns[closeBtns.length - 1])
  })

  it('无调用数据时显示明确提示且错误率展示为 — 而非 0%', async () => {
    getObservabilityOverview.mockResolvedValue({
      ...OVERVIEW,
      total_spans: 0,
      trace_count: 0,
      scoped_calls: 0,
      scoped_errors: 0,
      success_rate: 0,
      p50_duration_ms: null,
      p95_duration_ms: null,
      avg_duration_ms: null,
      input_tokens: 0,
      output_tokens: 0,
      cost_usd: 0,
      by_agent: [],
    })
    listObservabilityTraces.mockResolvedValue({
      items: [],
      pagination: { page: 1, limit: 20, total: 0, pages: 0 },
    })

    renderPage()

    expect(await screen.findByRole('status')).toHaveTextContent(
      '暂无调用数据，产生 Trace 后自动汇总'
    )
    expect(screen.getByText(/错误率 —/)).toBeInTheDocument()
    expect(screen.queryByText(/0\.0%/)).toBeNull()
    expect(screen.queryByText(/\(0%\)/)).toBeNull()
  })
})
