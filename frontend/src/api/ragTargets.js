import { apiClient } from './client'
import { endpoints } from './endpoints'

/** 获取预设外部 RAG 接入模板（Dify / FastGPT / WeKnora / OpenAI 兼容 / 自定义）。 */
export async function listRagTargetPresets() {
  const { data } = await apiClient.get(endpoints.ragTargets.presets)
  return data
}

/** 查询当前用户可访问的外部 RAG 被测目标列表。 */
export async function listRagTargets(params = {}) {
  const { data } = await apiClient.get(endpoints.ragTargets.root, { params })
  return data
}

/** 获取单个被测目标配置详情（含脱敏 Header 预览）。 */
export async function getRagTarget(targetId) {
  const { data } = await apiClient.get(endpoints.ragTargets.byId(targetId))
  return data
}

/** 创建外部 RAG 被测目标（Header 密钥后端加密落库）。 */
export async function createRagTarget(payload) {
  const { data } = await apiClient.post(endpoints.ragTargets.root, payload)
  return data
}

/** 更新外部 RAG 被测目标（不传 headers 时后端保留既有密文）。 */
export async function updateRagTarget(targetId, payload) {
  const { data } = await apiClient.put(endpoints.ragTargets.byId(targetId), payload)
  return data
}

/** 删除外部 RAG 被测目标。 */
export async function deleteRagTarget(targetId) {
  await apiClient.delete(endpoints.ragTargets.byId(targetId))
}

/** 保存前试跑草稿配置，探测接口连通性与黑盒/灰盒能力。 */
export async function testRagTargetDraft(payload) {
  const { data } = await apiClient.post(endpoints.ragTargets.testDraft, payload)
  return data
}

/** 对已保存的被测目标试跑单题并刷新探测状态。 */
export async function testRagTarget(targetId, payload = {}) {
  const { data } = await apiClient.post(endpoints.ragTargets.test(targetId), payload)
  return data
}
