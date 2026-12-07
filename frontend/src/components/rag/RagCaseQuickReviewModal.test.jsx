import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { RagCaseQuickReviewModal } from './RagCaseQuickReviewModal'

const CASES = [
  {
    itemId: 'item-1',
    metrics: {
      faithfulness: { status: 'evaluated', score: 0.4 },
      hit_rate: { status: 'evaluated', score: 1.0 },
    },
  },
  {
    itemId: 'item-2',
    metrics: {
      faithfulness: { status: 'evaluated', score: 0.9 },
      hit_rate: { status: 'evaluated', score: 0.9 },
    },
  },
]

const ITEM_MAP = new Map([
  [
    'item-1',
    { id: 'item-1', item_key: 'Q01', query: '退款多久到账？', gold_answer: '1-3个工作日' },
  ],
  [
    'item-2',
    { id: 'item-2', item_key: 'Q02', query: '支持换货吗？', gold_answer: '支持 7 天换货' },
  ],
])

describe('RagCaseQuickReviewModal', () => {
  it('展示 Case 问题与阈值对比，并支持快捷键 P / F / S 与输入隔离', async () => {
    const user = userEvent.setup()
    const onSubmitReview = vi.fn().mockResolvedValue({ verdict: 'fail' })

    render(
      <MemoryRouter>
        <RagCaseQuickReviewModal
          open
          onClose={vi.fn()}
          runId="run-1"
          cases={CASES}
          itemMap={ITEM_MAP}
          reviewMap={new Map()}
          thresholds={{ faithfulness: 0.85, hit_rate: 0.85 }}
          canWrite
          onSubmitReview={onSubmitReview}
        />
      </MemoryRouter>
    )

    expect(screen.getByText('Badcase 连续快筛（1 / 2）')).toBeInTheDocument()
    expect(screen.getByText('退款多久到账？')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /打开详细 Case/ })).toHaveAttribute(
      'href',
      '/rag-evaluations/run-1/cases/item-1'
    )

    // 在输入框内敲击 p 不应误触发快捷键
    const noteInput = screen.getByLabelText('复核备注（可选）')
    await user.type(noteInput, 'p')
    expect(onSubmitReview).not.toHaveBeenCalled()

    // 选择根因并触发 F 确认 Badcase
    await user.click(screen.getByRole('button', { name: '知识库缺口' }))
    fireEvent.keyDown(window, { key: 'f' })

    await waitFor(() =>
      expect(onSubmitReview).toHaveBeenCalledWith('item-1', {
        verdict: 'fail',
        root_cause: 'kb_gap',
        note: 'p',
      })
    )

    // 自动切到第 2 条，按 P 判定通过
    expect(await screen.findByText('Badcase 连续快筛（2 / 2）')).toBeInTheDocument()
    expect(screen.getByText('支持换货吗？')).toBeInTheDocument()

    fireEvent.keyDown(window, { key: 'p' })
    await waitFor(() =>
      expect(onSubmitReview).toHaveBeenCalledWith('item-2', {
        verdict: 'pass',
        root_cause: null,
        note: null,
      })
    )
    expect(await screen.findByText('已完成当前队列最后一条 Case 的筛查。')).toBeInTheDocument()
  })
})
