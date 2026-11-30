import { apiClient } from './client'
import { endpoints } from './endpoints'

/**
 * 管理员一键演示数据初始化 / 重置（P1）。
 * @param {{ reset?: boolean }} [payload]
 */
export async function seedDemoData(payload = { reset: false }) {
  const { data } = await apiClient.post(endpoints.demo.seed, payload)
  return data
}

/** 管理员清空当前租户演示数据（不影响非演示业务数据）。 */
export async function resetDemoData() {
  const { data } = await apiClient.post(endpoints.demo.reset)
  return data
}
