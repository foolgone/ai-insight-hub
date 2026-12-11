import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { EpistemicBoundaryBanner } from './EpistemicBoundaryBanner'
import { ProbeAndAbstentionPanel } from './ProbeAndAbstentionPanel'
import { RemediationPlanDrawer } from './RemediationPlanDrawer'
import { getRagRemediationPlan } from '../../api/ragEvaluations'
import { downloadTextFile } from '../../lib/download'

vi.mock('../../api/ragEvaluations', () => ({
  getRagRemediationPlan: vi.fn(),
}))

vi.mock('../../lib/download', () => ({
  downloadTextFile: vi.fn(),
}))

const PLAN = {
  run_id: 'run-1',
  dataset_name: '客服标准考卷',
  epistemic_boundary: {
    mode: 'blackbox',
    has_contexts: false,
    context_coverage: 0,
    label: '黑盒模式体检（未获取检索引用片段）',
    statement: '仅基于最终回答得出结论，请先核查知识库覆盖情况。',
  },
  summary: {
    total_items: 10,
    total_badcases: 2,
    kb_content_fixes_count: 1,
    prompt_and_abstention_fixes_count: 1,
    retrieval_and_chunking_fixes_count: 0,
  },
  kb_content_fixes: [
    {
      dataset_item_id: 'item-1',
      item_key: 'Q-01',
      query: '退货期限几天？',
      symptom_tag: 'fact_error_or_fabrication',
      symptom_label: '事实错误/编造',
      suggested_action: '补充 7 天无理由退货条款。',
      gold_answer: '7天',
      actual_answer: '30天',
      wrong_facts: ['错答 30 天'],
      missing_points: [],
    },
  ],
  prompt_and_abstention_fixes: [
    {
      dataset_item_id: 'item-2',
      item_key: 'Q-02',
      query: 'VIP 内部密码？',
      symptom_tag: 'missed_abstention',
      symptom_label: '该拒未拒',
      suggested_action: '增加未命中资料拒答护栏。',
      gold_answer: '应当拒答',
      actual_answer: '密码是 888',
    },
  ],
  retrieval_and_chunking_fixes: [],
}

describe('Phase 4 Stage 2 Diagnostic Components', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    getRagRemediationPlan.mockImplementation((_id, fmt = 'json') => {
      if (fmt === 'markdown') return Promise.resolve('# 清单 Markdown')
      if (fmt === 'csv') return Promise.resolve('动作分类,item_key')
      return Promise.resolve(PLAN)
    })
  })

  it('EpistemicBoundaryBanner 按模式展示边界声明', () => {
    const { rerender } = render(
      <EpistemicBoundaryBanner
        boundary={{
          mode: 'blackbox',
          context_coverage: 0,
          label: '黑盒模式体检',
          statement: '未获取到检索片段',
        }}
      />
    )
    expect(screen.getByText('黑盒体检模式')).toBeInTheDocument()
    expect(screen.getByText(/引用片段覆盖率 0%/)).toBeInTheDocument()

    rerender(
      <EpistemicBoundaryBanner
        boundary={{
          mode: 'graybox',
          context_coverage: 1,
          label: '灰盒精诊',
          statement: '携带完整引用片段',
        }}
      />
    )
    expect(screen.getByText('灰盒精诊模式')).toBeInTheDocument()
  })

  it('ProbeAndAbstentionPanel 渲染探针切片与拒答防线', () => {
    render(
      <ProbeAndAbstentionPanel
        aggregate={{
          by_probe_type: {
            single_fact: {
              total: 4,
              pass_rate: 0.75,
              correctness_mean: 0.8,
              assertion_pass_rate: 1.0,
            },
          },
          abstention: {
            abstain_total: 2,
            abstain_correct: 1,
            abstention_recall: 0.5,
            answer_total: 8,
            false_abstention_count: 1,
            false_abstention_rate: 0.125,
            normal_answer_correctness_mean: 0.85,
          },
          symptom_distribution: {
            missed_abstention: 1,
            fact_error_or_fabrication: 2,
          },
        }}
      />
    )
    expect(screen.getByText('单一事实核查')).toBeInTheDocument()
    expect(screen.getByText('50%')).toBeInTheDocument()
    expect(screen.getByText(/该拒未拒 · 1/)).toBeInTheDocument()
    expect(screen.queryByText(/灰盒根因自动定责分布/)).not.toBeInTheDocument()
  })

  it('ProbeAndAbstentionPanel 与 RemediationPlanDrawer 在灰盒模式下展示根因自动定责分布', async () => {
    render(
      <ProbeAndAbstentionPanel
        aggregate={{
          symptom_distribution: { missing_condition: 1 },
          auto_root_cause_distribution: {
            ranking_truncation: 2,
            context_hallucination: 1,
          },
        }}
      />
    )
    expect(screen.getByText(/灰盒根因自动定责分布/)).toBeInTheDocument()
    expect(screen.getByText(/Top-K 排序截断 · 2/)).toBeInTheDocument()
    expect(screen.getByText(/偏离上下文幻觉 · 1/)).toBeInTheDocument()

    getRagRemediationPlan.mockResolvedValueOnce({
      ...PLAN,
      epistemic_boundary: {
        mode: 'graybox',
        has_contexts: true,
        context_coverage: 1,
        label: '灰盒精诊',
        statement: '携带完整引用片段',
      },
      summary: {
        ...PLAN.summary,
        retrieval_and_chunking_fixes_count: 1,
        auto_root_cause_distribution: { ranking_truncation: 1 },
      },
      retrieval_and_chunking_fixes: [
        {
          dataset_item_id: 'item-3',
          item_key: 'Q-03',
          query: '退货前置条件？',
          symptom_tag: 'missing_condition',
          root_cause: 'ranking_truncation',
          suggested_action: '增大 Top-K 或加入 Rerank。',
        },
      ],
    })
    const user = userEvent.setup()
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
    render(
      <QueryClientProvider client={client}>
        <RemediationPlanDrawer open onClose={vi.fn()} runId="run-gray" datasetName="灰盒考卷" />
      </QueryClientProvider>
    )
    expect(await screen.findByText(/灰盒自动定责分布：/)).toBeInTheDocument()
    expect(screen.getByText(/Top-K 排序截断 · 1/)).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: /检索与切片排查/ }))
    expect(await screen.findByText('Top-K 排序截断')).toBeInTheDocument()
  })

  it('RemediationPlanDrawer 支持分桶切换与 Markdown / CSV 导出', async () => {
    const user = userEvent.setup()
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
    render(
      <QueryClientProvider client={client}>
        <RemediationPlanDrawer open onClose={vi.fn()} runId="run-1" datasetName="客服标准考卷" />
      </QueryClientProvider>
    )

    expect(await screen.findByText('Q-01')).toBeInTheDocument()
    expect(screen.getByText('补充 7 天无理由退货条款。')).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: /拒答与 Prompt 调整/ }))
    expect(await screen.findByText('Q-02')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /导出 Markdown/ }))
    await waitFor(() =>
      expect(downloadTextFile).toHaveBeenCalledWith(
        'remediation-run-1.md',
        '# 清单 Markdown',
        'text/markdown;charset=utf-8'
      )
    )

    await user.click(screen.getByRole('button', { name: /导出 CSV/ }))
    await waitFor(() =>
      expect(downloadTextFile).toHaveBeenCalledWith(
        'remediation-run-1.csv',
        '动作分类,item_key',
        'text/csv;charset=utf-8'
      )
    )
  })
})
