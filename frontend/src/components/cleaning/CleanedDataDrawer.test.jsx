import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { CleanedDataDrawer } from './CleanedDataDrawer'

const ITEM = {
  id: 'cd-1',
  dialogue_id: 'dlg-1',
  timestamp: '2026-10-24T10:30:00Z',
  user_message: '如何退款？',
  ai_response: '7 天内可无理由退款。',
  quality_score: 92.5,
  issues: ['缺少退款时效'],
  review_status: 'pending',
  metadata: { source: 'csv', session_id: 's-1' },
}

describe('CleanedDataDrawer', () => {
  it('展示对话、质量分、问题与元数据', () => {
    render(<CleanedDataDrawer item={ITEM} open onClose={() => {}} />)

    expect(screen.getByRole('dialog', { name: '清洗结果详情' })).toBeInTheDocument()
    expect(screen.getByText('如何退款？')).toBeInTheDocument()
    expect(screen.getByText('7 天内可无理由退款。')).toBeInTheDocument()
    expect(screen.getByText('质量分：92.5')).toBeInTheDocument()
    expect(screen.getByText('1 个问题')).toBeInTheDocument()
    expect(screen.getByText('缺少退款时效')).toBeInTheDocument()
    expect(screen.getByText('csv')).toBeInTheDocument()
  })

  it('无问题与元数据时展示无问题标签', () => {
    render(
      <CleanedDataDrawer item={{ ...ITEM, issues: [], metadata: null }} open onClose={() => {}} />
    )

    expect(screen.getByText('无问题')).toBeInTheDocument()
    expect(screen.queryByText('元数据')).toBeNull()
  })

  it('无数据时不渲染', () => {
    const { container } = render(<CleanedDataDrawer item={null} open onClose={() => {}} />)

    expect(container).toBeEmptyDOMElement()
  })

  it('结构化失败时展示「未切分」提示并把 issue 码翻成中文', () => {
    render(
      <CleanedDataDrawer
        item={{
          ...ITEM,
          issues: ['asr_transcript', 'mono_speaker_unknown', 'structure_unparsed'],
        }}
        open
        onClose={() => {}}
      />
    )

    expect(screen.getByRole('status')).toHaveTextContent('没有切分出问答对')
    expect(screen.getByText('来自 ASR 转写')).toBeInTheDocument()
    expect(screen.getByText('单声道，说话人未知')).toBeInTheDocument()
    expect(screen.getByText('未切分问答（整段保留）')).toBeInTheDocument()
  })

  it('部分切分时提示结果不完整', () => {
    render(
      <CleanedDataDrawer
        item={{ ...ITEM, issues: ['structure_partial'] }}
        open
        onClose={() => {}}
      />
    )

    expect(screen.getByRole('status')).toHaveTextContent('只有部分内容切分成功')
  })

  it('未知 issue 码原样展示，不吞掉信息', () => {
    render(
      <CleanedDataDrawer item={{ ...ITEM, issues: ['some_future_code'] }} open onClose={() => {}} />
    )

    expect(screen.getByText('some_future_code')).toBeInTheDocument()
  })

  it('保留脱敏前原文时展示前后对比并支持人工复核提交', async () => {
    const user = userEvent.setup()
    const onReviewSave = vi.fn()
    render(
      <CleanedDataDrawer
        item={{
          ...ITEM,
          user_message: '我的手机号是 [手机号已脱敏]',
          original_user_message: '我的手机号是 13812345678',
          issues: ['pii_redacted', 'pii:phone'],
        }}
        open
        onClose={() => {}}
        onReviewSave={onReviewSave}
      />
    )

    expect(screen.getByText('清洗 / 脱敏前原文对比')).toBeInTheDocument()
    expect(screen.getByText('我的手机号是 13812345678')).toBeInTheDocument()
    expect(screen.getByText('已自动脱敏')).toBeInTheDocument()
    expect(screen.getByText('已脱敏手机号')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '标记通过' }))
    expect(onReviewSave).toHaveBeenCalledWith(
      expect.objectContaining({
        user_message: '我的手机号是 [手机号已脱敏]',
        ai_response: '7 天内可无理由退款。',
        review_status: 'approved',
        quality_score: 92.5,
      })
    )

    const userTextarea = screen.getByRole('textbox', { name: '编辑用户消息' })
    await user.clear(userTextarea)
    await user.type(userTextarea, '修正后的用户问题')

    const aiTextarea = screen.getByRole('textbox', { name: '编辑 AI 回复' })
    await user.clear(aiTextarea)
    await user.type(aiTextarea, '修正后的客服回复')

    const noteInput = screen.getByRole('textbox', { name: '复核备注' })
    await user.type(noteInput, '人工校对完成')

    await user.click(screen.getByRole('button', { name: '保存修改' }))
    expect(onReviewSave).toHaveBeenLastCalledWith(
      expect.objectContaining({
        user_message: '修正后的用户问题',
        ai_response: '修正后的客服回复',
        review_note: '人工校对完成',
      })
    )

    await user.click(screen.getByRole('button', { name: '丢弃脏数据' }))
    expect(onReviewSave).toHaveBeenLastCalledWith(
      expect.objectContaining({
        review_status: 'discarded',
      })
    )
  })
})
