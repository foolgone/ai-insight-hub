import { apiClient } from './client'
import { endpoints } from './endpoints'

/** 查询当前用户的 Scoped API Key 列表（不含明文与哈希）。 */
export async function listApiKeys() {
  const { data } = await apiClient.get(endpoints.apiKeys.root)
  return data?.items || []
}

/** 创建新的 Scoped API Key（仅此一次响应携带明文 raw_key）。 */
export async function createApiKey(payload) {
  const { data } = await apiClient.post(endpoints.apiKeys.root, payload)
  return data
}

/** 立即吊销指定 API Key（204）。 */
export async function revokeApiKey(keyId) {
  await apiClient.delete(endpoints.apiKeys.byId(keyId))
}
