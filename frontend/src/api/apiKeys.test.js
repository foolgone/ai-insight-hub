import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createApiKey, listApiKeys, revokeApiKey } from './apiKeys'
import { apiClient } from './client'

vi.mock('./client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    delete: vi.fn(),
  },
}))

describe('apiKeys API', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('listApiKeys 请求 /api-keys 并返回 items 列表', async () => {
    apiClient.get.mockResolvedValueOnce({ data: { items: [{ id: 'k1', name: 'CI' }] } })
    const items = await listApiKeys()
    expect(apiClient.get).toHaveBeenCalledWith('/api-keys')
    expect(items).toEqual([{ id: 'k1', name: 'CI' }])
  })

  it('listApiKeys 缺省 items 时兜底返回空数组', async () => {
    apiClient.get.mockResolvedValueOnce({ data: {} })
    const items = await listApiKeys()
    expect(items).toEqual([])
  })

  it('createApiKey 提交创建载荷并返回完整响应', async () => {
    const payload = { name: 'Gate', scopes: ['rag:read'], expires_in_days: 90 }
    apiClient.post.mockResolvedValueOnce({ data: { id: 'k2', raw_key: 'aiih_live_abc' } })
    const data = await createApiKey(payload)
    expect(apiClient.post).toHaveBeenCalledWith('/api-keys', payload)
    expect(data.raw_key).toBe('aiih_live_abc')
  })

  it('revokeApiKey 调用 DELETE /api-keys/:id', async () => {
    apiClient.delete.mockResolvedValueOnce({})
    await revokeApiKey('k1')
    expect(apiClient.delete).toHaveBeenCalledWith('/api-keys/k1')
  })
})
