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
