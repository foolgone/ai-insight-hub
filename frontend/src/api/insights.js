import { apiClient } from './client'
import { endpoints } from './endpoints'

/**
 * 获取最新一次完成的对话洞察结果（GET /datasources/{id}/analysis/insights）。
 * @param {string} datasourceId
 * @param {{ start?: string, end?: string }} [params]
 */
export async function getLatestInsights(datasourceId, params = {}) {
  const { data } = await apiClient.get(endpoints.analysis.insightsResults(datasourceId), { params })
  return data
}

/**
 * 发起新的对话洞察分析任务（POST /datasources/{id}/analyze/insights，202）。
 * @param {string} datasourceId
 * @param {{ analyze_sentiment?: boolean, identify_trends?: boolean, find_pain_points?: boolean }} [payload]
 */
export async function triggerInsights(datasourceId, payload = {}) {
  const { data } = await apiClient.post(endpoints.analysis.insights(datasourceId), payload)
  return data
}

/**
 * 转写文本的结构化摘要（内容路由产出，analysis_type='other'）。
 * @param {string} datasourceId
 * @param {{ limit?: number }} [params]
 */
export async function listTranscriptSummaries(datasourceId, params = {}) {
  const { data } = await apiClient.get(endpoints.analysis.summaries(datasourceId), { params })
  return data
}
