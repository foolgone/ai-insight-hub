import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { CreateCleaningModal } from './CreateCleaningModal'
import { listDataSources } from '../../api/datasources'
import { inspectDatasourceColumns, startCleaning } from '../../api/cleaning'

vi.mock('../../api/datasources', () => ({
  listDataSources: vi.fn(),
  getDataSource: vi.fn(),
  createDataSource: vi.fn(),
  updateDataSource: vi.fn(),
  deleteDataSource: vi.fn(),
  uploadDataSourceFile: vi.fn(),
}))
vi.mock('../../api/cleaning', () => ({
  startCleaning: vi.fn(),
  inspectDatasourceColumns: vi.fn(),
  listCleanedData: vi.fn(),
  getCleanedData: vi.fn(),
  reviewCleanedData: vi.fn(),
  batchReviewCleanedData: vi.fn(),
}))

function renderModal(onClose = () => {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <CreateCleaningModal open onClose={onClose} defaultDatasourceId="ds-1" />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('CreateCleaningModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    listDataSources.mockResolvedValue({
      items: [
        { id: 'ds-1', name: '客服1月' },
        { id: 'ds-2', name: '销售2月' },
      ],
      pagination: { total: 2 },
    })
    startCleaning.mockResolvedValue({ task_id: 't-1' })
    inspectDatasourceColumns.mockResolvedValue({
      filename: 'chat.csv',
      format: 'csv',
      columns: ['客户问题', '客服回答', '时间'],
      suggested_mapping: {
        user_message: '客户问题',
        ai_response: '客服回答',
        timestamp: '时间',
      },
      sample_rows: [
        { 客户问题: '你好', 客服回答: '您好，请问有什么可以帮您？', 时间: '2026-12-06' },
      ],
      total_rows: 10,
      structured: true,
    })
  })

  it('默认选中数据源、自动探测列映射并提交完整清洗配置', async () => {
    const onClose = vi.fn()
    const user = userEvent.setup()
    renderModal(onClose)

    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: '选择数据源' })).toHaveTextContent('客服1月')
    )
    expect(await screen.findByText(/结构化字段映射（已探测 3 列）/)).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: '用户消息列' })).toHaveTextContent('客户问题')
    expect(screen.getByText(/预计处理样本/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '启动清洗' }))

    await waitFor(() =>
      expect(startCleaning).toHaveBeenCalledWith('ds-1', {
        dataIds: undefined,
        config: {
          remove_duplicates: true,
          dedup_mode: 'mark',
          normalize_text: true,
          parse_mode: 'auto',
          field_mapping: {
            user_message: '客户问题',
            ai_response: '客服回答',
            timestamp: '时间',
          },
          pii_redaction: {
            phone: true,
            id_card: true,
            email: false,
            bank_card: true,
          },
        },
      })
    )
    await waitFor(() => expect(onClose).toHaveBeenCalled())
  })

  it('关闭去重开关并勾选邮箱脱敏后正确提交', async () => {
    const user = userEvent.setup()
    renderModal()
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: '选择数据源' })).toHaveTextContent('客服1月')
    )

    await user.click(screen.getByRole('switch', { name: /去重/ }))
    await user.click(screen.getByRole('checkbox', { name: '手机号' }))
    await user.click(screen.getByRole('checkbox', { name: '身份证号' }))
    await user.click(screen.getByRole('checkbox', { name: '邮箱' }))
    await user.click(screen.getByRole('checkbox', { name: '银行卡号' }))
    await user.click(screen.getByRole('button', { name: '启动清洗' }))

    await waitFor(() =>
      expect(startCleaning).toHaveBeenCalledWith(
        'ds-1',
        expect.objectContaining({
          config: expect.objectContaining({
            remove_duplicates: false,
            normalize_text: true,
            pii_redaction: {
              phone: false,
              id_card: false,
              email: true,
              bank_card: false,
            },
          }),
        })
      )
    )
  })

  it('已有任务运行时展示错误', async () => {
    startCleaning.mockRejectedValue({ status: 409, code: 'TASK_ALREADY_RUNNING' })
    const user = userEvent.setup()
    renderModal()
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: '选择数据源' })).toHaveTextContent('客服1月')
    )

    await user.click(screen.getByRole('button', { name: '启动清洗' }))

    expect(await screen.findByText('已有同类任务在运行，请稍后再试')).toBeInTheDocument()
  })

  it('遇 428 缺 Key 拦截时自动关闭自身，避免与凭据弹窗叠层', async () => {
    startCleaning.mockRejectedValue({ status: 428, code: 'LLM_KEY_REQUIRED' })
    const onClose = vi.fn()
    const user = userEvent.setup()
    renderModal(onClose)
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: '选择数据源' })).toHaveTextContent('客服1月')
    )

    await user.click(screen.getByRole('button', { name: '启动清洗' }))

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
  })

  it('无数据源时提供新建/管理入口，不留下空白死路', async () => {
    listDataSources.mockResolvedValue({ items: [], pagination: { total: 0 } })
    renderModal()

    expect(await screen.findByRole('alert')).toHaveTextContent('还没有可用数据源')
    expect(screen.getByRole('link', { name: '新建数据源' })).toHaveAttribute(
      'href',
      '/data-sources?action=create'
    )
    expect(screen.getByRole('link', { name: '去数据源管理' })).toHaveAttribute(
      'href',
      '/data-sources'
    )
    expect(screen.getByRole('button', { name: '启动清洗' })).toBeDisabled()
    expect(startCleaning).not.toHaveBeenCalled()
  })
})
