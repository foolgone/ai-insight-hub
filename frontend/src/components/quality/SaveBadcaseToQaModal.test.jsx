import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { SaveBadcaseToQaModal } from './SaveBadcaseToQaModal'
import { getQaDataset, importQaDatasetItems, listQaDatasets } from '../../api/qaDatasets'

vi.mock('../../api/qaDatasets', () => ({
  listQaDatasets: vi.fn(),
  getQaDataset: vi.fn(),
  importQaDatasetItems: vi.fn(),
}))

function renderModal(props = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <SaveBadcaseToQaModal
          open
          onClose={vi.fn()}
          question="我要退款"
          referenceAnswer="3-5个工作日原路退回"
          {...props}
        />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('SaveBadcaseToQaModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    listQaDatasets.mockResolvedValue({
      items: [{ id: 'ds-qa-1', name: '售后回归集' }],
    })
    getQaDataset.mockResolvedValue({
      id: 'ds-qa-1',
      name: '售后回归集',
      versions: [{ id: 'ver-1', version: 1, status: 'draft', item_count: 2 }],
    })
    importQaDatasetItems.mockResolvedValue({ imported: 1 })
  })

  it('选择草稿版本并一键导入 Badcase 到 QA 数据集', async () => {
    const onClose = vi.fn()
    const user = userEvent.setup()
    renderModal({ onClose })

    expect(await screen.findByText('售后回归集')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '确认加入' }))

    await waitFor(() =>
      expect(importQaDatasetItems).toHaveBeenCalledWith('ds-qa-1', 'ver-1', [
        expect.objectContaining({
          item_key: expect.stringMatching(/^BADCASE-/),
          query: '我要退款',
          gold_answer: '3-5个工作日原路退回',
          category: 'badcase',
          source: 'quality_badcase',
          split: 'test',
        }),
      ])
    )
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
  })

  it('无 QA 数据集时展示前往创建引导', async () => {
    listQaDatasets.mockResolvedValue({ items: [] })
    renderModal()

    expect(await screen.findByRole('link', { name: '前往 QA 数据集' })).toHaveAttribute(
      'href',
      '/qa-datasets'
    )
  })
})
