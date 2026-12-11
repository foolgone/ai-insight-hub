import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ByoTraceImportModal } from './ByoTraceImportModal'
import { importByoTraces, listDatasetVersions, listDatasets } from '../../api/ragEvaluations'

vi.mock('../../api/ragEvaluations', () => ({
  listDatasets: vi.fn(),
  listDatasetVersions: vi.fn(),
  importByoTraces: vi.fn(),
}))

function renderModal({ open = true, onClose = vi.fn(), onImported = vi.fn() } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  return render(
    <QueryClientProvider client={client}>
      <ByoTraceImportModal open={open} onClose={onClose} onImported={onImported} />
    </QueryClientProvider>
  )
}

describe('ByoTraceImportModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    listDatasets.mockResolvedValue({
      items: [{ id: 'ds-1', name: '售后考卷' }],
    })
    listDatasetVersions.mockResolvedValue([
      { id: 'ver-1', version: 1, status: 'published', item_count: 20 },
    ])
    importByoTraces.mockResolvedValue({
      run_id: 'run-byo-1',
      task_id: 'task-1',
      status: 'pending',
      matched_items: 2,
      unmatched_count: 0,
      with_contexts_count: 1,
      detected_mode: 'partial_graybox',
    })
  })

  it('解析 JSONL 并提交导入请求', async () => {
    const user = userEvent.setup()
    const onImported = vi.fn()
    renderModal({ onImported })

    await waitFor(() => expect(listDatasets).toHaveBeenCalled())
    await user.click(screen.getByRole('combobox', { name: '选择数据集' }))
    await user.click(await screen.findByText('售后考卷'))

    await waitFor(() => expect(listDatasetVersions).toHaveBeenCalledWith('ds-1'))
    await user.click(screen.getByRole('combobox', { name: '选择已发布版本' }))
    await user.click(await screen.findByText(/v1 · 已发布/))

    const input = screen.getByLabelText(/日志内容/)
    await user.click(input)
    await user.paste(
      '{"item_key":"Q1","answer":"7天退货","retrieved_contexts":[]}\n{"item_key":"Q2","answer":"提供发票抬头","retrieved_contexts":[{"content":"片段"}]}'
    )

    expect(await screen.findByText(/混合模式（部分含片段）/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '导入并启动评测' }))
    await waitFor(() =>
      expect(importByoTraces).toHaveBeenCalledWith(
        expect.objectContaining({
          dataset_version_id: 'ver-1',
          include_retrieval_metrics: false,
          traces: expect.arrayContaining([
            expect.objectContaining({ item_key: 'Q1', answer: '7天退货' }),
          ]),
        })
      )
    )
    expect(onImported).toHaveBeenCalledWith(
      expect.objectContaining({ run_id: 'run-byo-1', detected_mode: 'partial_graybox' })
    )
  })

  it('格式错误时拦截并提示错误信息', async () => {
    const user = userEvent.setup()
    renderModal()

    await waitFor(() => expect(listDatasets).toHaveBeenCalled())
    await user.click(screen.getByRole('combobox', { name: '选择数据集' }))
    await user.click(await screen.findByText('售后考卷'))
    await waitFor(() => expect(listDatasetVersions).toHaveBeenCalled())
    await user.click(screen.getByRole('combobox', { name: '选择已发布版本' }))
    await user.click(await screen.findByText(/v1 · 已发布/))

    const input = screen.getByLabelText(/日志内容/)
    await user.click(input)
    await user.paste('{invalid json')

    expect(await screen.findByText(/JSON \/ JSONL 解析失败/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '导入并启动评测' }))
    expect(importByoTraces).not.toHaveBeenCalled()
  })

  it('开启检索指标后可选择证据匹配模式并透传给后端', async () => {
    const user = userEvent.setup()
    renderModal()

    await waitFor(() => expect(listDatasets).toHaveBeenCalled())
    await user.click(screen.getByRole('combobox', { name: '选择数据集' }))
    await user.click(await screen.findByText('售后考卷'))
    await waitFor(() => expect(listDatasetVersions).toHaveBeenCalled())
    await user.click(screen.getByRole('combobox', { name: '选择已发布版本' }))
    await user.click(await screen.findByText(/v1 · 已发布/))

    await user.click(screen.getByRole('switch', { name: /计算检索层指标/ }))
    await user.click(screen.getByRole('combobox', { name: '证据匹配模式' }))
    await user.click(await screen.findByText('宽松子串匹配（substring，推荐外部灰盒）'))

    const input = screen.getByLabelText(/日志内容/)
    await user.click(input)
    await user.paste(
      '{"item_key":"Q1","answer":"7天退货","retrieved_contexts":[{"content":"原文"}]}'
    )

    await user.click(screen.getByRole('button', { name: '导入并启动评测' }))
    await waitFor(() =>
      expect(importByoTraces).toHaveBeenCalledWith(
        expect.objectContaining({
          dataset_version_id: 'ver-1',
          include_retrieval_metrics: true,
          evidence_match_mode: 'substring',
        })
      )
    )
  })
})
