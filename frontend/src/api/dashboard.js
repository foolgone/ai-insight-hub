import { apiClient } from './client'
import { endpoints } from './endpoints'

/**
 * 仪表盘聚合概览（GET /dashboard/summary，P2-7）。
 * @param {{ datasource_id?: string, days?: number, recent_limit?: number }} [params]
 * @returns {Promise<{ counts: Object, quality_distribution: Object[], trend: Object[], recent_tasks: Object[] }>}
 */
export async function getDashboardSummary(params = {}) {
  const { data } = await apiClient.get(endpoints.dashboard.summary, { params })
  return data
}
