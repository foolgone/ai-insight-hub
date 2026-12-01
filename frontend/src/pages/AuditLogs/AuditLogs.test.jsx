import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import AuditLogs from './index'
import { listAllAuditLogs, listAuditLogs } from '../../api/auditLogs'
import { useAuthStore } from '../../stores/authStore'

vi.mock('../../api/auditLogs', () => ({
  listAuditLogs: vi.fn(),
  listAllAuditLogs: vi.fn(),
}))

const SAMPLE_ROW = {
  id: 101,
  event_id: '11111111-1111-1111-1111-111111111111',
  user_id: '22222222-2222-2222-2222-222222222222',
  tenant_id: '33333333-3333-3333-3333-333333333333',
  action: 'data.delete',
  resource_type: 'datasource',
  resource_id: '44444444-4444-4444-4444-444444444444',
  before: { name: '电商对话源' },
  after: null,
  details: { force: false },
  ip_address: '10.0.0.1',
  created_at: '2026-12-01T10:00:00Z',
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <AuditLogs />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('AuditLogsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAuthStore.setState({ user: { id: 'u-admin', role: 'tenant_admin', name: 'Admin' } })
    listAuditLogs.mockResolvedValue({
      items: [SAMPLE_ROW],
      pagination: { page: 1, limit: 20, total: 1, pages: 1 },
    })
  })

  afterEach(() => {
    useAuthStore.setState({ user: null })
  })

  it('denies non-admin users without querying API', () => {
    useAuthStore.setState({ user: { id: 'u-user', role: 'user', name: 'User' } })
    renderPage()
    expect(screen.getByText('权限不足')).toBeInTheDocument()
    expect(listAuditLogs).not.toHaveBeenCalled()
  })

  it('lists logs, filters by action/resource, resets, refreshes, and opens detail modal', async () => {
    const user = userEvent.setup()
    renderPage()

    expect(await screen.findByText('data.delete')).toBeInTheDocument()
    expect(screen.getByText('datasource')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '查看' }))
    expect(await screen.findByText('审计详情 · data.delete')).toBeInTheDocument()
    expect(screen.getByText(/电商对话源/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '关闭' }))

    await user.click(screen.getByRole('combobox', { name: /按动作筛选审计日志/ }))
    await user.click(await screen.findByRole('option', { name: /数据删除/ }))
    await waitFor(() =>
      expect(listAuditLogs).toHaveBeenLastCalledWith(
        expect.objectContaining({ action: 'data.delete' })
      )
    )

    await user.click(screen.getByRole('combobox', { name: /按资源类型筛选审计日志/ }))
    await user.click(await screen.findByRole('option', { name: /数据源/ }))
    await waitFor(() =>
      expect(listAuditLogs).toHaveBeenLastCalledWith(
        expect.objectContaining({ resource_type: 'datasource' })
      )
    )

    await user.click(screen.getByRole('button', { name: '重置筛选' }))
    await waitFor(() => expect(listAuditLogs).toHaveBeenLastCalledWith({ page: 1, limit: 20 }))

    await user.click(screen.getByRole('button', { name: '刷新' }))
    await waitFor(() => expect(listAuditLogs).toHaveBeenCalled())

    listAllAuditLogs.mockResolvedValue([SAMPLE_ROW])
    await user.click(screen.getByRole('button', { name: '导出 JSON' }))
    await waitFor(() => expect(listAllAuditLogs).toHaveBeenCalledTimes(1))
    await user.click(screen.getByRole('button', { name: '导出 CSV' }))
    await waitFor(() => expect(listAllAuditLogs).toHaveBeenCalledTimes(2))
  })
})
