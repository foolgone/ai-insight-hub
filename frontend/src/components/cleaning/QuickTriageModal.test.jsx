import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QuickTriageModal } from './QuickTriageModal'

const ITEMS = [
  {
    id: 'cd-1',
    dialogue_id: 'dlg-0001',
    timestamp: '2026-12-06T10:00:00Z',
    user_message: '我的手机号是 [手机号已脱敏]',
    ai_response: '已为您查询订单。',
    original_user_message: '我的手机号是 13812345678',
    quality_score: 78.5,
    issues: ['pii_redacted'],
    review_status: 'pending',
  },
  {
    id: 'cd-2',
    dialogue_id: 'dlg-0002',
    timestamp: '2026-12-06T10:05:00Z',
    user_message: '测试消息',
    ai_response: '嗯',
    quality_score: 30,
    issues: ['duplicate'],
    review_status: 'pending',
  },
]

describe('QuickTriageModal', () => {
  it('支持按钮与快捷键连续快筛并自动切到下一条直到完成', async () => {
    const user = userEvent.setup()
    const onDecision = vi.fn().mockResolvedValue(undefined)
    const onClose = vi.fn()

    render(<QuickTriageModal open items={ITEMS} onClose={onClose} onDecision={onDecision} />)

    expect(screen.getByText('人工连续快筛（1 / 2）')).toBeInTheDocument()
    expect(screen.getByText(/我的手机号是 13812345678/)).toBeInTheDocument()
    expect(screen.getByText('已自动脱敏')).toBeInTheDocument()

    // 快捷键 A 通过第一条
    fireEvent.keyDown(window, { key: 'a' })
    await waitFor(() => expect(onDecision).toHaveBeenCalledWith(ITEMS[0], 'approved'))

    // 自动切到第二条
    expect(await screen.findByText('人工连续快筛（2 / 2）')).toBeInTheDocument()
    expect(screen.getByText('测试消息')).toBeInTheDocument()

    // 点击丢弃第二条
    await user.click(screen.getByRole('button', { name: /丢弃/ }))
    await waitFor(() => expect(onDecision).toHaveBeenCalledWith(ITEMS[1], 'discarded'))

    expect(await screen.findByText('本批清洗记录已全部快筛完毕')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '完成并返回' }))
    expect(onClose).toHaveBeenCalled()
  })

  it('支持跳过与打开详细编辑', async () => {
    const user = userEvent.setup()
    const onOpenDetail = vi.fn()
    const onClose = vi.fn()

    render(
      <QuickTriageModal
        open
        items={ITEMS}
        onClose={onClose}
        onDecision={vi.fn()}
        onOpenDetail={onOpenDetail}
      />
    )

    fireEvent.keyDown(window, { key: 's' })
    expect(await screen.findByText('人工连续快筛（2 / 2）')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '打开详细编辑' }))
    expect(onClose).toHaveBeenCalled()
    expect(onOpenDetail).toHaveBeenCalledWith(ITEMS[1])
  })
})
