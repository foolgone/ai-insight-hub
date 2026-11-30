import { apiClient } from './client'
import { endpoints } from './endpoints'

/**
 * 获取近 N 天 LLM 成本与 Token 用量汇总（P2-4）。
 * @param {{ days?: number }} [params]
 */
export async function getCostSummary(params = { days: 7 }) {
  const { data } = await apiClient.get(endpoints.cost.summary, { params })
  return data
}
