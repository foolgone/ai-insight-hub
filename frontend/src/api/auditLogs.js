import { apiClient } from './client'
import { endpoints } from './endpoints'

/**
 * 分页查询租户审计日志（仅平台/租户管理员，M4-A PR-4b）。
 * @param {{ page?: number, limit?: number, action?: string, resource_type?: string, user_id?: string }} [params]
 */
export async function listAuditLogs(params = {}) {
  const { data } = await apiClient.get(endpoints.auditLogs.list, { params })
  return data
}

export async function listAllAuditLogs(params = {}, maxPages = 10) {
  const all = []
  const limit = 100
  for (let page = 1; page <= maxPages; page += 1) {
    const res = await listAuditLogs({ ...params, page, limit })
    const batch = res?.items || []
    all.push(...batch)
    const total = Number(res?.pagination?.total ?? all.length)
    if (all.length >= total || batch.length < limit) break
  }
  return all
}
