import { describe, expect, it } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { CopilotProbeCard } from './CopilotProbeCard'

describe('CopilotProbeCard', () => {
  it('展示基线与实验组对比表、最优推荐、涨跌差值、错误组、回答对比展开和 Playground 跳转', async () => {
    const report = {
      run_id: 'run-1',
      item_id: 'item-1',
      item_key: 'Q-001',
      query: '七天无理由退货谁出运费？',
      epistemic_boundary: 'blackbox_only',
      boundary_note: '黑盒模式下已忽略检索内部参数',
      primary_metric: 'answer_correctness',
      winner_label: '方案A：调高 top_k',
      probes_used: 2,
      probes_budget: 3,
      playground_url: '/rag-evaluations/playground?run_id=run-1&item_id=item-1',
      baseline: {
        scores: { answer_correctness: 0.4, answer_relevancy: 0.6 },
        answer_preview: '原始含糊回答',
      },
      variants: [
        {
          label: '方案A：调高 top_k',
          params: { top_k: 10, temperature: 0, system_prompt: '严格作答' },
          status: 'ok',
          scores: { answer_correctness: 0.9, answer_relevancy: 0.85 },
          deltas: { answer_correctness: 0.5, answer_relevancy: 0.25 },
          answer_preview: '买家原因退货由买家承担，质量问题由商家承担。',
          latency_ms: 320,
        },
        {
          label: '方案B：超时失败组',
          params: { top_k: 20 },
          status: 'error',
          error: '试跑超时（>45s）',
          scores: {},
          deltas: {},
        },
      ],
    }

    const user = userEvent.setup()
    render(
      <MemoryRouter>
        <CopilotProbeCard report={report} />
      </MemoryRouter>
    )

    expect(screen.getByText('Playground 实测对比 · Q-001')).toBeInTheDocument()
    expect(screen.getByText('黑盒实测')).toBeInTheDocument()
    expect(screen.getByText('试跑 2/3')).toBeInTheDocument()
    expect(screen.getByText('黑盒模式下已忽略检索内部参数')).toBeInTheDocument()
    expect(screen.getByText('最优')).toBeInTheDocument()
    expect(screen.getByText('top_k=10')).toBeInTheDocument()
    expect(screen.getByText('temp=0')).toBeInTheDocument()
    expect(screen.getByText('自定义 Prompt')).toBeInTheDocument()
    expect(screen.getByText('+0.50')).toBeInTheDocument()
    expect(screen.getByText('320ms')).toBeInTheDocument()
    expect(screen.getByText('试跑超时（>45s）')).toBeInTheDocument()

    expect(screen.queryByText('原始含糊回答')).toBeNull()
    await user.click(screen.getByRole('button', { name: /查看各组回答对比/ }))
    expect(screen.getByText('原始含糊回答')).toBeInTheDocument()
    expect(screen.getByText('买家原因退货由买家承担，质量问题由商家承担。')).toBeInTheDocument()

    expect(screen.getByRole('link', { name: '在 Playground 中继续调试' })).toHaveAttribute(
      'href',
      '/rag-evaluations/playground?run_id=run-1&item_id=item-1'
    )
  })
})
