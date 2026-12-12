import { apiClient } from './client'
import { endpoints } from './endpoints'

/**
 * RAG 批量评测（Phase 3C）与只读依赖（数据集 / Trace）。
 * 全部复用现有后端 API，不新增路由。
 */

/** @param {{ page?: number, limit?: number, status?: string, execution_mode?: string, adapter?: string, dataset_id?: string }} [params] */
export async function listRagEvaluations(params = {}) {
  const { data } = await apiClient.get(endpoints.ragEvaluations.root, { params })
  return data
}

/** @param {string} runId */
export async function getRagEvaluation(runId) {
  const { data } = await apiClient.get(endpoints.ragEvaluations.byId(runId))
  return data
}

/** @param {string} runId @param {{ page?: number, limit?: number, metric_name?: string, status?: string, dataset_item_id?: string }} [params] */
export async function listRagEvaluationResults(runId, params = {}) {
  const { data } = await apiClient.get(endpoints.ragEvaluations.results(runId), { params })
  return data
}

/**
 * 拉取一个 Run 的全部结果（分页），最多 maxRows 行。
 * P1-2：对比页不能只看前 100 条；按 page/limit 拉完。
 * 限流/网关错误按 Retry-After 退避重试；仍失败由调用方展示错误与重试。
 * @param {string} runId
 * @param {{ pageSize?: number, maxRows?: number }} [options]
 */
export async function listAllRagEvaluationResults(runId, { pageSize = 100, maxRows = 1000 } = {}) {
  const first = await fetchPageWithRetry(() =>
    listRagEvaluationResults(runId, { page: 1, limit: pageSize })
  )
  const firstItems = Array.isArray(first?.items) ? first.items : []
  const total = Number(first?.pagination?.total ?? firstItems.length)
  const totalPages = Math.min(
    Number(first?.pagination?.pages ?? Math.ceil(total / pageSize)),
    Math.ceil(maxRows / pageSize) || 1
  )
  const items = [...firstItems]
  // 串行拉页：避免一次并发过多触发限流；5-10 页的延迟可忽略。
  for (let page = 2; page <= totalPages; page += 1) {
    const payload = await fetchPageWithRetry(() =>
      listRagEvaluationResults(runId, { page, limit: pageSize })
    )
    if (Array.isArray(payload?.items)) items.push(...payload.items)
  }
  const capped = items.slice(0, maxRows)
  return {
    items: capped,
    total,
    loaded: capped.length,
    truncated: total > capped.length,
    totalPages,
  }
}

const RETRYABLE_STATUS = new Set([429, 502, 503, 504])

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms))
}

async function fetchPageWithRetry(fetcher) {
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await fetcher()
    } catch (error) {
      const status = Number(error?.status) || 0
      const retryable = status === 0 || RETRYABLE_STATUS.has(status)
      if (!retryable || attempt >= 2) throw error
      const retryAfterMs = Math.min(Number(error?.retryAfter || 0) * 1000, 10000)
      await sleep(retryAfterMs || 500 * 2 ** attempt)
    }
  }
}

/** @param {string} runId @param {{ page?: number, limit?: number, metric_name?: string }} [params] */
export async function listRagEvaluationFailures(runId, params = {}) {
  const { data } = await apiClient.get(endpoints.ragEvaluations.failures(runId), { params })
  return data
}

/** @param {{ dataset_version_id: string, execution_mode: string, adapter?: string, split?: string, limit?: number, top_k?: number, judge_prompt_version?: string, judge_metrics?: string[] }} payload */
export async function createRagEvaluation(payload) {
  const { data } = await apiClient.post(endpoints.ragEvaluations.root, payload)
  return data
}

/** @param {string} runId */
export async function retryRagEvaluation(runId) {
  const { data } = await apiClient.post(endpoints.ragEvaluations.retry(runId))
  return data
}

/** @param {string} runId */
export async function cancelRagEvaluation(runId) {
  const { data } = await apiClient.post(endpoints.ragEvaluations.cancel(runId))
  return data
}

/** @param {string} runId */
export async function listRagCaseReviews(runId) {
  const { data } = await apiClient.get(endpoints.ragEvaluations.reviews(runId))
  return data
}

/** @param {string} runId @param {string} itemId @param {Object} payload */
export async function upsertRagCaseReview(runId, itemId, payload) {
  const { data } = await apiClient.put(endpoints.ragEvaluations.caseReview(runId, itemId), payload)
  return data
}

/** @param {string} runId @param {string} itemId @param {Object} [payload] */
export async function promoteRagCaseToGap(runId, itemId, payload = {}) {
  const { data } = await apiClient.post(endpoints.ragEvaluations.promoteGap(runId, itemId), payload)
  return data
}

/**
 * 针对已完成 Run 的 Badcase 发起调参专项回归（Phase 3B）。
 * @param {string} runId
 * @param {Object} [payload]
 */
export async function rerunRagBadcases(runId, payload = {}) {
  const { data } = await apiClient.post(endpoints.ragEvaluations.rerunBadcases(runId), payload)
  return data
}

/**
 * 按数据集查询多轮迭代趋势（Phase 3B，默认过滤 badcase_rerun 子集）。
 * @param {{ dataset_id: string, dataset_version_id?: string, adapter?: string, include_subset_runs?: boolean, limit?: number }} params
 */
export async function getRagEvaluationTrends(params) {
  const { data } = await apiClient.get(endpoints.ragEvaluations.trends, { params })
  return data
}

/**
 * 获取 Judge 人工校准与 Badcase 根因分布看板数据（Phase 3B）。
 * @param {{ dataset_id?: string, metric_name?: string, days?: number }} [params]
 */
export async function getRagEvaluationCalibration(params = {}) {
  const { data } = await apiClient.get(endpoints.ragEvaluations.calibration, { params })
  return data
}

/**
 * BYO-Traces 离线导入评测（支持黑盒无上下文或灰盒含上下文日志，Phase 4 1B）。
 * @param {Object} payload
 */
export async function importByoTraces(payload) {
  const { data } = await apiClient.post(endpoints.ragEvaluations.importTraces, payload)
  return data
}

/**
 * 纵向复测对比（基线 Run vs 候选 Run 四态迁移，Phase 4 1B）。
 * @param {{ baseline_run_id: string, candidate_run_id: string }} params
 */
export async function compareRagEvaluations(params) {
  const { data } = await apiClient.get(endpoints.ragEvaluations.compare, { params })
  return data
}

/**
 * 获取或导出《RAG 知识库优化整改清单》（json / markdown / csv，Phase 4 1B）。
 * @param {string} runId
 * @param {'json'|'markdown'|'csv'} [format='json']
 */
export async function getRagRemediationPlan(runId, format = 'json') {
  const { data } = await apiClient.get(endpoints.ragEvaluations.remediationPlan(runId), {
    params: { format },
    responseType: format === 'json' ? 'json' : 'text',
  })
  return data
}

/**
 * 单题 Playground 即时重跑与评分诊断。
 * @param {Object} payload
 */
export async function runRagPlayground(payload) {
  const { data } = await apiClient.post(endpoints.ragEvaluations.playground, payload)
  return data
}

/** @param {string} traceId */
export async function getRagTrace(traceId) {
  const { data } = await apiClient.get(endpoints.rag.trace(traceId))
  return data
}

/** @param {string} datasetId @param {string} versionId */
export async function getDatasetVersionPreflight(datasetId, versionId) {
  const { data } = await apiClient.get(endpoints.qaDatasets.versionPreflight(datasetId, versionId))
  return data
}

/** @param {{ page?: number, limit?: number }} [params] */
export async function listDatasets(params = {}) {
  const { data } = await apiClient.get(endpoints.qaDatasets.root, { params })
  return data
}

/** @param {string} datasetId */
export async function listDatasetVersions(datasetId) {
  const { data } = await apiClient.get(endpoints.qaDatasets.versions(datasetId))
  return data
}

/** @param {string} datasetId @param {string} versionId @param {{ page?: number, limit?: number }} [params] */
export async function listDatasetItems(datasetId, versionId, params = {}) {
  const { data } = await apiClient.get(endpoints.qaDatasets.items(datasetId, versionId), {
    params,
  })
  return data
}

/** @param {string} datasetId @param {string} versionId @param {string} itemId */
export async function getDatasetItem(datasetId, versionId, itemId) {
  const { data } = await apiClient.get(endpoints.qaDatasets.item(datasetId, versionId, itemId))
  return data
}

/**
 * 拉取一个数据集版本的全部条目（分页），最多 maxRows 行。
 * 对比页需要 item_key/question 补齐 120+ Case 的元数据，不能只看前 100 条。
 * @param {string} datasetId
 * @param {string} versionId
 * @param {{ pageSize?: number, maxRows?: number }} [options]
 */
export async function listAllDatasetItems(
  datasetId,
  versionId,
  { pageSize = 100, maxRows = 1000 } = {}
) {
  const first = await fetchPageWithRetry(() =>
    listDatasetItems(datasetId, versionId, { page: 1, limit: pageSize })
  )
  const firstItems = Array.isArray(first?.items) ? first.items : []
  const total = Number(first?.pagination?.total ?? firstItems.length)
  const totalPages = Math.min(
    Number(first?.pagination?.pages ?? Math.ceil(total / pageSize)),
    Math.ceil(maxRows / pageSize) || 1
  )
  const items = [...firstItems]
  for (let page = 2; page <= totalPages; page += 1) {
    const payload = await fetchPageWithRetry(() =>
      listDatasetItems(datasetId, versionId, { page, limit: pageSize })
    )
    if (Array.isArray(payload?.items)) items.push(...payload.items)
  }
  const capped = items.slice(0, maxRows)
  return {
    items: capped,
    total,
    loaded: capped.length,
    truncated: total > capped.length,
    totalPages,
  }
}
