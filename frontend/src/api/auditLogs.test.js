import { describe, expect, it, vi } from 'vitest'
import { apiClient } from './client'
import { listAuditLogs } from './auditLogs'

vi.mock('./client', () => ({
  apiClient: { get: vi.fn() },
}))

describe('auditLogs api', () => {
  it('calls GET /audit-logs with filter params', async () => {
    apiClient.get.mockResolvedValue({ data: { items: [], pagination: { total: 0 } } })
    const res = await listAuditLogs({ page: 1, limit: 20, action: 'data.delete' })
    expect(apiClient.get).toHaveBeenCalledWith('/audit-logs', {
      params: { page: 1, limit: 20, action: 'data.delete' },
    })
    expect(res.items).toEqual([])
  })
})
