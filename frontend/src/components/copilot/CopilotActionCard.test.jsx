import { beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { CopilotActionCard } from './CopilotActionCard'
import { useCancelCopilotAction, useConfirmCopilotAction } from '../../hooks/useCopilot'
import { notify } from '../../lib/toast'

vi.mock('../../hooks/useCopilot', () => ({
  useConfirmCopilotAction: vi.fn(),
  useCancelCopilotAction: vi.fn(),
}))

vi.mock('../../lib/toast', () => ({
  notify: {
    success: vi.fn(),
    error: vi.fn(),
  },
}))

function renderCard(card, props = {}) {
  return render(
    <MemoryRouter>
      <CopilotActionCard card={card} {...props} />
    </MemoryRouter>
  )
}

describe('CopilotActionCard', () => {
  const confirmMutate = vi.fn()
  const cancelMutate = vi.fn()

  beforeEach(() => {
    vi.clearAllMocks()
    useConfirmCopilotAction.mockReturnValue({ mutateAsync: confirmMutate, isPending: false })
    useCancelCopilotAction.mockReturnValue({ mutateAsync: cancelMutate, isPending: false })
  })

  it('支持 rerun_badcases 参数微调、确认执行并展示跳转结果链接（黑盒隐藏检索字段）', async () => {
    const onCardChange = vi.fn()
    const card = {
      action_id: 'act-rerun',
      action_type: 'rerun_badcases',
      title: '发起 Badcase 专项重跑（4 题）',
      summary: '调高 top_k 验证',
      status: 'pending',
      risk_level: 'medium',
      payload: { scope: 'both', top_k: 5, temperature: 0.2 },
      preview: {
        matched_count: 4,
        sample_item_keys: ['Q-001', 'Q-002'],
        epistemic_boundary: 'blackbox_only',
        boundary_note: '黑盒模式已忽略检索内部参数',
      },
    }
    confirmMutate.mockResolvedValueOnce({
      ...card,
      status: 'executed',
      result: {
        run_id: 'run-new',
        total_items: 4,
        status: 'pending',
        redirect_url: '/rag-evaluations/run-new',
      },
    })

    const user = userEvent.setup()
    renderCard(card, { onCardChange })

    expect(screen.getByText('需确认')).toBeInTheDocument()
    expect(screen.getByText('黑盒模式已忽略检索内部参数')).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: '检索模式' })).toBeNull()

    const topKInput = screen.getByLabelText('top_k（1–50）')
    fireEvent.change(topKInput, { target: { value: '12' } })
    await user.type(screen.getByLabelText('系统提示词覆盖（可选）'), '严格按证据作答')

    await user.click(screen.getByRole('button', { name: '确认执行' }))

    await waitFor(() =>
      expect(confirmMutate).toHaveBeenCalledWith({
        actionId: 'act-rerun',
        payloadOverride: expect.objectContaining({
          scope: 'both',
          top_k: 12,
          system_prompt: '严格按证据作答',
        }),
      })
    )
    expect(screen.getByText('已执行')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '查看结果' })).toHaveAttribute(
      'href',
      '/rag-evaluations/run-new'
    )
    expect(onCardChange).toHaveBeenCalledTimes(1)
  })

  it('灰盒 rerun_badcases 展示检索模式控件，确认失败时显示错误提示', async () => {
    confirmMutate.mockRejectedValueOnce({ status: 409, message: '动作已处理' })
    const user = userEvent.setup()
    renderCard({
      action_id: 'act-gb',
      action_type: 'rerun_badcases',
      title: '灰盒回归',
      summary: '调优检索模式',
      status: 'pending',
      risk_level: 'medium',
      payload: { scope: 'both', retrieval_mode: 'hybrid', hybrid_alpha: 0.5 },
      preview: { matched_count: 2, epistemic_boundary: 'graybox_full' },
    })

    expect(screen.getByRole('combobox', { name: '检索模式' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '确认执行' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('动作已处理')
    expect(notify.error).toHaveBeenCalledWith('动作已处理')
  })

  it('支持 add_qa_draft_items / extract_qa_draft_items 删除条目（清空后禁用确认）并支持取消', async () => {
    const card = {
      action_id: 'act-extract',
      action_type: 'extract_qa_draft_items',
      title: '提炼 2 条对话为 QA 考题草稿',
      summary: '沉淀真实考题',
      status: 'pending',
      risk_level: 'low',
      payload: {
        dataset_id: null,
        new_dataset_name: '数据清洗考题集',
        items: [
          { record_id: 'r1', query: '怎么退货？', gold_answer: '7天无理由' },
          { record_id: 'r2', query: '支持开发票吗？', expected_behavior: 'abstain' },
        ],
      },
      preview: {
        datasource_name: '售后日志',
        item_count: 2,
        available_datasets: [{ id: 'ds-1', name: '已有考卷' }],
      },
    }
    cancelMutate.mockResolvedValueOnce({ ...card, status: 'cancelled' })

    const user = userEvent.setup()
    renderCard(card)

    await user.click(screen.getByRole('button', { name: '移除第 1 条考题' }))
    expect(screen.queryByText('怎么退货？')).toBeNull()
    await user.click(screen.getByRole('button', { name: '移除第 1 条考题' }))
    expect(screen.getByRole('button', { name: '确认执行' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: '取消' }))
    await waitFor(() => expect(cancelMutate).toHaveBeenCalledWith('act-extract'))
    expect(screen.getByText('已取消')).toBeInTheDocument()
  })

  it('支持 batch_review_cleaned_data 与 record_knowledge_gap 表单与执行结果渲染', async () => {
    confirmMutate.mockResolvedValueOnce({
      action_id: 'act-clean',
      action_type: 'batch_review_cleaned_data',
      title: '批量通过 3 条清洗记录',
      summary: '高分通过',
      status: 'executed',
      result: { updated_count: 3, review_status: 'approved' },
    })

    const user = userEvent.setup()
    renderCard({
      action_id: 'act-clean',
      action_type: 'batch_review_cleaned_data',
      title: '批量通过 3 条清洗记录',
      summary: '高分通过',
      status: 'pending',
      risk_level: 'medium',
      payload: { review_status: 'approved', review_note: '' },
      preview: { matched_count: 3, datasource_name: '工单表' },
    })

    await user.type(screen.getByLabelText('审核备注（可选）'), '抽检合格')
    await user.click(screen.getByRole('button', { name: '确认执行' }))
    expect(await screen.findByText('已批量更新 3 条记录为 approved')).toBeInTheDocument()

    renderCard({
      action_id: 'act-gap',
      action_type: 'record_knowledge_gap',
      title: '登记知识缺口 · Q-009',
      summary: '缺少运费口径',
      status: 'pending',
      risk_level: 'low',
      payload: { item_id: 'item-9', priority: 'high' },
      preview: { item_key: 'Q-009', query: '退货谁出运费？' },
    })
    expect(screen.getByText('题目：退货谁出运费？')).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: '缺口优先级' })).toBeInTheDocument()
  })
})
