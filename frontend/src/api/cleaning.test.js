import { beforeEach, describe, expect, it, vi } from 'vitest'
import { apiClient } from './client'
import {
  batchReviewCleanedData,
  batchReviewCleanedDataByFilter,
  getCleanedData,
  getCleanedDataReviewSummary,
  inspectDatasourceColumns,
  listCleanedData,
  reviewCleanedData,
  startCleaning,
} from './cleaning'

vi.mock('./client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
  },
}))

describe('cleaning api', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('调用 startCleaning / inspectDatasourceColumns / listCleanedData / getCleanedData', async () => {
    apiClient.post.mockResolvedValueOnce({ data: { task_id: 't-1' } })
    expect(
      await startCleaning('ds-1', { dataIds: ['r-1'], config: { parse_mode: 'auto' } })
    ).toEqual({ task_id: 't-1' })

    apiClient.get.mockResolvedValueOnce({ data: { columns: ['a', 'b'], structured: true } })
    expect(await inspectDatasourceColumns('ds-1')).toEqual({
      columns: ['a', 'b'],
      structured: true,
    })

    apiClient.get.mockResolvedValueOnce({ data: { items: [], pagination: { total: 0 } } })
    expect(await listCleanedData('ds-1', { review_status: 'pending' })).toEqual({
      items: [],
      pagination: { total: 0 },
    })

    apiClient.get.mockResolvedValueOnce({ data: { id: 'cd-1' } })
    expect(await getCleanedData('ds-1', 'cd-1')).toEqual({ id: 'cd-1' })
  })

  it('调用 reviewCleanedData 和 batchReviewCleanedData', async () => {
    apiClient.patch.mockResolvedValueOnce({ data: { id: 'cd-1', review_status: 'approved' } })
    expect(
      await reviewCleanedData('ds-1', 'cd-1', { review_status: 'approved', quality_score: 95 })
    ).toEqual({ id: 'cd-1', review_status: 'approved' })

    apiClient.post.mockResolvedValueOnce({ data: { updated_count: 2, review_status: 'discarded' } })
    expect(
      await batchReviewCleanedData('ds-1', { ids: ['cd-1', 'cd-2'], review_status: 'discarded' })
    ).toEqual({ updated_count: 2, review_status: 'discarded' })

    apiClient.get.mockResolvedValueOnce({
      data: {
        total: 10,
        pending: 6,
        approved: 3,
        discarded: 1,
        triage: { green: 5, gray: 3, red: 2 },
        triage_pending: { green: 3, gray: 2, red: 1 },
      },
    })
    expect((await getCleanedDataReviewSummary('ds-1')).total).toBe(10)

    apiClient.post.mockResolvedValueOnce({ data: { updated_count: 3, review_status: 'approved' } })
    expect(
      await batchReviewCleanedDataByFilter('ds-1', {
        review_status: 'approved',
        triage_zone: 'green',
      })
    ).toEqual({ updated_count: 3, review_status: 'approved' })
  })
})
