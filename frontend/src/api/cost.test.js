import { describe, expect, it, vi } from 'vitest'
import { apiClient } from './client'
import { getCostSummary } from './cost'

vi.mock('./client', () => ({
  apiClient: { get: vi.fn() },
}))

describe('cost api', () => {
  it('calls GET /cost/summary with days param', async () => {
    apiClient.get.mockResolvedValue({ data: { days: 14, total_calls: 3 } })
    const res = await getCostSummary({ days: 14 })
    expect(apiClient.get).toHaveBeenCalledWith('/cost/summary', { params: { days: 14 } })
    expect(res.total_calls).toBe(3)
  })
})
