import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import CleanedReview from './index'
import {
  batchReviewCleanedData,
  batchReviewCleanedDataByFilter,
  getCleanedData,
  getCleanedDataReviewSummary,
  listCleanedData,
  reviewCleanedData,
} from '../../api/cleaning'
import { useTaskStream } from '../../hooks/useTaskStream'
import { useDatasourceStore } from '../../stores/datasourceStore'

vi.mock('../../api/cleaning', () => ({
  startCleaning: vi.fn(),
  inspectDatasourceColumns: vi.fn(),
  listCleanedData: vi.fn(),
  getCleanedData: vi.fn(),
  getCleanedDataReviewSummary: vi.fn(),
  reviewCleanedData: vi.fn(),
  batchReviewCleanedData: vi.fn(),
  batchReviewCleanedDataByFilter: vi.fn(),
}))
vi.mock('../../hooks/useTaskStream', () => ({
  useTaskStream: vi.fn(() => ({ connected: false })),
}))
vi.mock('../../hooks/useCopilot', () => ({
  useCopilotConfigQuery: vi.fn(() => ({ data: { cleaning: { enabled: true } } })),
}))
vi.mock('../../components/copilot/CopilotDrawer', () => ({
  CopilotDrawer: ({ open, onCitationClick }) =>
    open ? (
      <div role="dialog" aria-label="数据清洗 AI 助手">
        <button
          type="button"
          onClick={() => onCitationClick?.({ kind: 'cleaned_record', id: 'cd-remote' })}
        >
          查看远程引用
        </button>
      </div>
    ) : null,
}))

const CLEANED_ITEM = {
  id: 'cd-1',
  dialogue_id: 'dlg-1',
  source_order: 1,
  timestamp: '2026-10-24T10:30:00Z',
  user_message: '如何退款？',
  ai_response: '7 天内可无理由退款。',
  quality_score: 88,
  issues: [],
  review_status: 'pending',
  metadata: { source: 'rule_parser' },
}

const TRANSCRIPT_ITEM = {
  id: 'cd-2',
  dialogue_id: 'dlg-2',
  source_order: 2,
  timestamp: null,
  user_message: '介绍一下你的项目',
  ai_response: '我做过 RAG 评测工作台。',
  quality_score: 76,
  issues: ['speaker_inferred'],
  review_status: 'pending',
  metadata: { source: 'asr_structured' },
}

const NULL_ORDER_TEXT_ITEM = {
  id: 'cd-3',
  dialogue_id: 'dlg-3',
  source_order: null,
  timestamp: null,
  user_message: '纯文本记录',
  ai_response: '纯文本回复',
  quality_score: 65,
  issues: [],
  review_status: 'pending',
  metadata: { source: 'llm' },
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <CleanedReview />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('CleanedReviewPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    useDatasourceStore.setState({ currentId: 'ds-1' })
    listCleanedData.mockResolvedValue({
      items: [CLEANED_ITEM, TRANSCRIPT_ITEM, NULL_ORDER_TEXT_ITEM],
      pagination: { page: 1, limit: 20, total: 3, pages: 1 },
    })
    getCleanedData.mockResolvedValue({ ...CLEANED_ITEM, id: 'cd-remote', source_order: 9 })
    reviewCleanedData.mockResolvedValue({ ...CLEANED_ITEM, review_status: 'approved' })
    batchReviewCleanedData.mockResolvedValue({ updated_count: 1, review_status: 'approved' })
    batchReviewCleanedDataByFilter.mockResolvedValue({
      updated_count: 2,
      review_status: 'approved',
    })
    getCleanedDataReviewSummary.mockResolvedValue({
      total: 10,
      pending: 6,
      approved: 3,
      discarded: 1,
      triage: { green: 5, gray: 3, red: 2 },
      triage_pending: { green: 3, gray: 2, red: 1 },
    })
  })

  afterEach(() => {
    useDatasourceStore.setState({ currentId: null })
    localStorage.clear()
  })

  it('默认按原始顺序请求并展示序号与来源徽章', async () => {
    renderPage()

    expect(await screen.findByRole('heading', { name: '清洗结果与人工筛选' })).toBeInTheDocument()
    expect(await screen.findByText('如何退款？')).toBeInTheDocument()
    expect(listCleanedData).toHaveBeenCalledWith(
      'ds-1',
      expect.objectContaining({ sort: 'source_order', page: 1, limit: 20 })
    )
    expect(screen.getByText('#1')).toBeInTheDocument()
    expect(screen.getByText('对话')).toBeInTheDocument()
    expect(screen.getByText('#2')).toBeInTheDocument()
    expect(screen.getByText('转写')).toBeInTheDocument()
    expect(screen.getByText('#3')).toBeInTheDocument()
    expect(screen.getByText('文本')).toBeInTheDocument()
  })

  it('未选择数据源时展示引导且不发起查询', async () => {
    useDatasourceStore.setState({ currentId: null })
    renderPage()

    expect(await screen.findByText('尚未选择数据源')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '去数据源管理' })).toHaveAttribute(
      'href',
      '/data-sources'
    )
    expect(screen.getByRole('link', { name: '去数据清洗' })).toHaveAttribute(
      'href',
      '/data-cleaning'
    )
    expect(listCleanedData).not.toHaveBeenCalled()
  })

  it('数据源 404 时清理本地选中项', async () => {
    useDatasourceStore.setState({ currentId: 'ds-deleted' })
    listCleanedData.mockRejectedValue({ status: 404, code: 'NOT_FOUND' })
    renderPage()

    await waitFor(() => expect(useDatasourceStore.getState().currentId).toBeNull())
    expect(await screen.findByText('尚未选择数据源')).toBeInTheDocument()
  })

  it('清洗或切分任务 completed 后自动刷新结果', async () => {
    let calls = 0
    listCleanedData.mockReset()
    listCleanedData.mockImplementation(() => {
      calls += 1
      return Promise.resolve(
        calls === 1
          ? { items: [], pagination: { page: 1, limit: 20, total: 0, pages: 0 } }
          : { items: [CLEANED_ITEM], pagination: { page: 1, limit: 20, total: 1, pages: 1 } }
      )
    })

    renderPage()
    expect(await screen.findByText('当前筛选条件下暂无清洗结果')).toBeInTheDocument()

    const { onTasks } = useTaskStream.mock.calls.at(-1)[1]
    act(() => {
      onTasks({
        items: [{ id: 't-struct', task_type: 'structure', status: 'completed' }],
      })
    })

    expect(await screen.findByText('如何退款？')).toBeInTheDocument()
  })

  it('支持切换排序、勾选批量通过、单条详情复核与 AI 助手引用打开', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('如何退款？')

    // 切换排序
    await user.click(screen.getByRole('combobox', { name: '排序方式' }))
    await user.click(await screen.findByRole('option', { name: '质量分从高到低' }))
    await waitFor(() =>
      expect(listCleanedData).toHaveBeenLastCalledWith(
        'ds-1',
        expect.objectContaining({ sort: '-quality_score' })
      )
    )

    // 勾选批量通过
    await user.click(screen.getByRole('checkbox', { name: '选择 cd-1' }))
    expect(screen.getByText(/已选择/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '批量通过' }))
    await waitFor(() =>
      expect(batchReviewCleanedData).toHaveBeenCalledWith('ds-1', {
        ids: ['cd-1'],
        review_status: 'approved',
      })
    )

    // 打开详情抽屉并单条复核（含序号徽章）
    await user.click(screen.getAllByRole('button', { name: '查看' })[0])
    expect(await screen.findByRole('dialog', { name: '清洗结果详情' })).toBeInTheDocument()
    expect(screen.getByText('序号：#1')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '标记通过' }))
    await waitFor(() =>
      expect(reviewCleanedData).toHaveBeenCalledWith(
        'ds-1',
        'cd-1',
        expect.objectContaining({ review_status: 'approved' })
      )
    )

    // 关闭详情抽屉并打开 AI 数据助手，点击远程引用
    await user.keyboard('{Escape}')
    await user.click(screen.getByRole('button', { name: 'AI 数据助手' }))
    expect(await screen.findByRole('dialog', { name: '数据清洗 AI 助手' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '查看远程引用' }))
    await waitFor(() => expect(getCleanedData).toHaveBeenCalledWith('ds-1', 'cd-remote'))
  })

  it('展示三区分流卡片、行内快捷操作、筛选批量处理与连续快筛', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('如何退款？')

    expect(await screen.findByText(/人工复核进度：4 \/ 10/)).toBeInTheDocument()
    expect(screen.getByText('绿区 · 建议通过')).toBeInTheDocument()
    expect(screen.getByText('灰区 · 重点复核')).toBeInTheDocument()
    expect(screen.getByText('红区 · 建议丢弃')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '聚焦灰区待审' }))
    await waitFor(() =>
      expect(listCleanedData).toHaveBeenLastCalledWith(
        'ds-1',
        expect.objectContaining({ triage_zone: 'gray', review_status: 'pending' })
      )
    )

    await user.click(screen.getAllByRole('button', { name: '通过' })[0])
    await waitFor(() =>
      expect(reviewCleanedData).toHaveBeenCalledWith('ds-1', 'cd-1', {
        review_status: 'approved',
      })
    )

    await user.click(screen.getByRole('button', { name: '一键通过待审' }))
    await user.click(await screen.findByRole('button', { name: '确认全部通过' }))
    await waitFor(() =>
      expect(batchReviewCleanedDataByFilter).toHaveBeenCalledWith(
        'ds-1',
        expect.objectContaining({
          review_status: 'approved',
          triage_zone: 'green',
          current_review_status: 'pending',
        })
      )
    )

    await user.click(screen.getByRole('button', { name: '进入连续快筛' }))
    expect(await screen.findByRole('dialog', { name: /人工连续快筛/ })).toBeInTheDocument()
  })
})
