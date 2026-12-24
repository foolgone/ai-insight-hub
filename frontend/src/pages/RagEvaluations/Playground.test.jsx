import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import RagEvaluationPlayground from './Playground'
import {
  getDatasetItem,
  getRagEvaluation,
  listRagEvaluationResults,
  runRagPlayground,
} from '../../api/ragEvaluations'
import { listDataSources } from '../../api/datasources'
import { listRagTargets } from '../../api/ragTargets'

vi.mock('../../api/ragEvaluations', () => ({
  getRagEvaluation: vi.fn(),
  getDatasetItem: vi.fn(),
  listRagEvaluationResults: vi.fn(),
  runRagPlayground: vi.fn(),
}))

vi.mock('../../api/datasources', () => ({
  listDataSources: vi.fn(),
}))

vi.mock('../../api/ragTargets', () => ({
  listRagTargets: vi.fn(),
}))

function renderPlayground(route = '/rag-evaluations/playground') {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route path="/rag-evaluations/playground" element={<RagEvaluationPlayground />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('RagEvaluationPlayground', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    listDataSources.mockResolvedValue({ items: [] })
    listRagTargets.mockResolvedValue({
      items: [
        {
          id: 'tgt-1',
          name: 'WeKnora 客服系统',
          env_tag: 'staging',
          detected_capability: 'graybox',
        },
      ],
    })
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('自由模式运行调试并展示中文指标、回答与上下文，支持打开指标说明抽屉', async () => {
    const user = userEvent.setup()
    runRagPlayground.mockResolvedValue({
      trace_id: 'trace-pg-1',
      dataset_item_id: null,
      adapter: 'knowledge_base',
      execution_mode: 'query',
      context_source: 'kb_pgvector',
      context_available: true,
      execution_status: 'success',
      error_message: null,
      query: '7天无理由退货运费谁承担？',
      answer: '非质量问题退货运费由买家承担。',
      retrieved_contexts: [
        {
          document_id: 'd1',
          chunk_id: 'chk-1',
          title: '退货规则',
          rank: 1,
          score: 0.912,
          content: '非商品质量问题产生的退货运费由买家自行承担。',
        },
      ],
      metrics: {
        hit_rate: {
          metric_name: 'hit_rate',
          metric_version: 'v1',
          status: 'evaluated',
          score: 1.0,
        },
        answer_correctness: {
          metric_name: 'answer_correctness',
          metric_version: 'v3',
          status: 'evaluated',
          score: 0.95,
        },
      },
      epistemic_boundary: {
        mode: 'graybox',
        context_coverage: 1,
        label: '灰盒精诊（含全部检索引用片段）',
        statement: '当前为灰盒模式诊断。',
      },
      symptom_tag: null,
      auto_root_cause: null,
      latency_ms: 85,
      total_latency_ms: 210,
    })

    renderPlayground()
    expect(await screen.findByRole('heading', { name: '单题 Playground 调试' })).toBeInTheDocument()

    await user.type(screen.getByLabelText('测试问题（Query）'), '7天无理由退货运费谁承担？')
    await user.click(screen.getByRole('button', { name: '立即运行调试' }))

    await waitFor(() =>
      expect(runRagPlayground).toHaveBeenCalledWith(
        expect.objectContaining({
          query: '7天无理由退货运费谁承担？',
          adapter: 'knowledge_base',
          execution_mode: 'query',
          top_k: 5,
        })
      )
    )

    expect(await screen.findByText('灰盒精诊模式')).toBeInTheDocument()
    expect(screen.getByText('命中率')).toBeInTheDocument()
    expect(screen.getByText('答案正确性')).toBeInTheDocument()
    expect(screen.getByText('非质量问题退货运费由买家承担。')).toBeInTheDocument()
    expect(screen.getByText('非商品质量问题产生的退货运费由买家自行承担。')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '查看链路 Trace' })).toHaveAttribute(
      'href',
      '/observability?rag_trace_id=trace-pg-1'
    )

    await user.click(screen.getByRole('button', { name: '指标说明' }))
    expect(await screen.findByRole('dialog', { name: 'RAG 评测指标说明' })).toBeInTheDocument()
  })

  it('从 Badcase 一键带入后自动回填题目/参数并对比原分与 Δ', async () => {
    const user = userEvent.setup()
    getRagEvaluation.mockResolvedValue({
      id: 'run-bad-1',
      dataset_id: 'ds-1',
      dataset_version_id: 'ver-1',
      dataset_name: '售后考卷',
      adapter: 'http_target',
      target_id: 'tgt-1',
      execution_mode: 'query',
      retrieval_config: { top_k: 8, evidence_match_mode: 'substring' },
      config_snapshot: {
        metrics: ['hit_rate'],
        judge_metrics: ['faithfulness', 'answer_correctness'],
      },
    })
    getDatasetItem.mockResolvedValue({
      id: 'item-bad-1',
      item_key: 'Q-08',
      query: '发票多久开具？',
      gold_answer: '订单签收后 3 个工作日内开具电子发票。',
      gold_evidence: [{ evidence_text: '签收后 3 个工作日内开具电子发票' }],
      item_metadata: { expected_behavior: 'answer' },
    })
    listRagEvaluationResults.mockResolvedValue({
      items: [
        { metric_name: 'answer_correctness', status: 'evaluated', score: 0.4 },
        { metric_name: 'hit_rate', status: 'evaluated', score: 0.0 },
      ],
    })
    runRagPlayground.mockResolvedValue({
      trace_id: 'trace-pg-2',
      dataset_item_id: 'item-bad-1',
      adapter: 'http_target',
      execution_mode: 'query',
      context_source: 'external_http',
      context_available: true,
      execution_status: 'success',
      error_message: null,
      query: '发票多久开具？',
      answer: '签收后 3 个工作日内开具电子发票。',
      retrieved_contexts: [
        {
          document_id: 'd2',
          chunk_id: 'c2',
          title: '开票说明',
          rank: 1,
          score: 0.94,
          content: '签收后 3 个工作日内开具电子发票。',
        },
      ],
      metrics: {
        hit_rate: {
          metric_name: 'hit_rate',
          metric_version: 'v1',
          status: 'evaluated',
          score: 1.0,
        },
        answer_correctness: {
          metric_name: 'answer_correctness',
          metric_version: 'v3',
          status: 'evaluated',
          score: 0.95,
        },
      },
      epistemic_boundary: {
        mode: 'graybox',
        context_coverage: 1,
        label: '灰盒精诊',
        statement: '携带完整引用片段',
      },
      symptom_tag: null,
      auto_root_cause: null,
      latency_ms: 95,
      total_latency_ms: 280,
    })

    renderPlayground('/rag-evaluations/playground?run_id=run-bad-1&item_id=item-bad-1')

    expect(await screen.findByText(/已从 Badcase 带入：Run/)).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.getByLabelText('测试问题（Query）')).toHaveValue('发票多久开具？')
    )
    expect(screen.getByLabelText('参考答案（Gold Answer，可选，用于计算正确性）')).toHaveValue(
      '订单签收后 3 个工作日内开具电子发票。'
    )
    expect(screen.getByLabelText('top_k（1–50）')).toHaveValue(8)

    await user.click(screen.getByRole('button', { name: '立即运行调试' }))

    await waitFor(() =>
      expect(runRagPlayground).toHaveBeenCalledWith(
        expect.objectContaining({
          adapter: 'http_target',
          target_id: 'tgt-1',
          dataset_item_id: 'item-bad-1',
          top_k: 8,
          evidence_match_mode: 'substring',
        })
      )
    )
    expect(await screen.findByText(/0\.40 → 0\.95 \(\+0\.550\)/)).toBeInTheDocument()
    expect(screen.getByText(/0\.00 → 1\.00 \(\+1\.000\)/)).toBeInTheDocument()
  })

  it('问题为空时禁用开始按钮并提示原因；点击示例问题仅填入不自动提交', async () => {
    const user = userEvent.setup()
    renderPlayground()

    const runBtn = await screen.findByRole('button', { name: '立即运行调试' })
    expect(runBtn).toBeDisabled()
    expect(runBtn).toHaveAttribute('title', '先输入问题')
    expect(screen.getByText('先输入问题后即可开始调试')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '7天无理由退货运费谁承担？' }))
    expect(screen.getByLabelText('测试问题（Query）')).toHaveValue('7天无理由退货运费谁承担？')
    expect(runBtn).toBeEnabled()
    expect(runRagPlayground).not.toHaveBeenCalled()
  })
})
