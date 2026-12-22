import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { CopilotExportCard } from './CopilotExportCard'

const exportCleanedDataMock = vi.fn()
const downloadBlobFileMock = vi.fn()
const notifySuccessMock = vi.fn()
const notifyErrorMock = vi.fn()

vi.mock('../../api/datasources', () => ({
  exportCleanedData: (...args) => exportCleanedDataMock(...args),
}))

vi.mock('../../lib/download', () => ({
  downloadBlobFile: (...args) => downloadBlobFileMock(...args),
}))

vi.mock('../../lib/toast', () => ({
  notify: {
    success: (...args) => notifySuccessMock(...args),
    error: (...args) => notifyErrorMock(...args),
  },
}))

describe('CopilotExportCard', () => {
  it('展示筛选摘要、切换导出格式并触发下载与 Markdown 预览', async () => {
    const fakeBlob = new Blob(['id,msg'], { type: 'text/csv' })
    exportCleanedDataMock.mockResolvedValueOnce({
      blob: fakeBlob,
      filename: 'cleaned-data-demo-20261221.csv',
    })

    const artifact = {
      datasource_id: 'ds-123',
      datasource_name: '售后清洗库',
      format: 'md',
      format_label: 'Markdown (.md)',
      available_formats: [
        { value: 'md', label: 'Markdown (.md)' },
        { value: 'csv', label: 'CSV (.csv)' },
        { value: 'xlsx', label: 'Excel (.xlsx)' },
        { value: 'jsonl', label: 'JSONL (.jsonl)' },
      ],
      matched_count: 15,
      export_count: 10,
      truncated: true,
      filters: { triage_zone: 'green', review_status: 'approved', search: '退款' },
      include_original: true,
      limit: 10,
      preview_md: '# 数据清洗导出 · 售后清洗库\n\n## 1. 记录 #11111111',
    }

    const user = userEvent.setup()
    render(<CopilotExportCard artifact={artifact} />)

    expect(screen.getByText('清洗数据导出 · 售后清洗库')).toBeInTheDocument()
    expect(screen.getByText('导出 10/15 条')).toBeInTheDocument()
    expect(screen.getByText('三区：绿区（高质量）')).toBeInTheDocument()
    expect(screen.getByText('状态：已通过')).toBeInTheDocument()
    expect(screen.getByText('关键词：退款')).toBeInTheDocument()
    expect(screen.getByText('含原文对照')).toBeInTheDocument()

    expect(screen.queryByText(/记录 #11111111/)).toBeNull()
    await user.click(screen.getByRole('button', { name: '查看 Markdown 预览' }))
    expect(screen.getByText(/记录 #11111111/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'CSV (.csv)' }))
    await user.click(screen.getByRole('button', { name: '纯净知识库版' }))
    await user.click(screen.getByRole('button', { name: '自定义模板' }))
    const tplInput = screen.getByLabelText('自定义导出模板')
    fireEvent.change(tplInput, { target: { value: 'Q{index}: {user_message}' } })
    await user.click(screen.getByRole('button', { name: '下载 CSV (.csv)' }))

    await waitFor(() => {
      expect(exportCleanedDataMock).toHaveBeenCalledWith('ds-123', {
        format: 'csv',
        template: 'custom',
        custom_template: 'Q{index}: {user_message}',
        triage_zone: 'green',
        review_status: 'approved',
        search: '退款',
        include_original: true,
        limit: 10,
      })
    })
    expect(downloadBlobFileMock).toHaveBeenCalledWith('cleaned-data-demo-20261221.csv', fakeBlob)
    expect(notifySuccessMock).toHaveBeenCalledWith('已开始下载 cleaned-data-demo-20261221.csv')
  })
})
