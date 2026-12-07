import { apiClient } from './client'
import { endpoints } from './endpoints'

/**
 * 获取 Agent 监控概览（成功率、P50/P95 延迟、Token、成本与时序趋势）。
 * @param {{ hours?: number, agent_name?: string, latency_scope?: 'agent'|'root'|'llm', user_id?: string }} [params]
 */
export async function getObservabilityOverview(params = {}) {
  const { data } = await apiClient.get(endpoints.observability.overview, { params })
  return data
}

/**
 * 两阶段分页检索链路 Trace 列表。
 * @param {Object} [params]
 */
export async function listObservabilityTraces(params = {}) {
  const { data } = await apiClient.get(endpoints.observability.traces, { params })
  return data
}

/**
 * 获取单条 Trace 的完整 Span 瀑布详情。
 * @param {string} traceId
 */
export async function getObservabilityTraceDetail(traceId) {
  const { data } = await apiClient.get(endpoints.observability.traceDetail(traceId))
  return data
}

/**
 * 将可观测 Trace（及其关联 RAG 上下文）一键回流到 QA 数据集草稿。
 * @param {string} traceId
 * @param {Object} payload
 */
export async function promoteTraceToDatasetItem(traceId, payload) {
  const { data } = await apiClient.post(
    endpoints.observability.promoteDatasetItem(traceId),
    payload
  )
  return data
}
