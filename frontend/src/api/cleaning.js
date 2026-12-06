import { apiClient } from './client'
import { endpoints } from './endpoints'

/**
 * 触发数据清洗（POST /datasources/{id}/clean，202）。
 * @param {string} datasourceId
 * @param {{ dataIds?: string[], config?: Object }} [options]
 * @returns {Promise<{ task_id: string, estimated_duration: number, message: string }>}
 */
export async function startCleaning(datasourceId, { dataIds = [], config } = {}) {
  const { data } = await apiClient.post(endpoints.datasources.clean(datasourceId), {
    data_ids: dataIds,
    ...(config ? { config } : {}),
  })
  return data
}

/**
 * 探测数据源结构化字段与推荐列映射（GET /datasources/{id}/columns）。
 * @param {string} datasourceId
 * @returns {Promise<{ filename: string|null, format: string|null, columns: string[], suggested_mapping: Object, sample_rows: Object[], total_rows: number, structured: boolean }>}
 */
export async function inspectDatasourceColumns(datasourceId) {
  const { data } = await apiClient.get(endpoints.datasources.columns(datasourceId))
  return data
}

/**
 * 清洗结果列表（GET /datasources/{id}/cleaned-data）。
 * @param {string} datasourceId
 * @param {Object} [params] page/limit/quality_score_min/quality_score_max/has_issues/review_status/date_from/date_to
 * @returns {Promise<{ items: Object[], pagination: Object }>}
 */
export async function listCleanedData(datasourceId, params = {}) {
  const { data } = await apiClient.get(endpoints.datasources.cleanedData(datasourceId), {
    params,
  })
  return data
}

/**
 * 清洗结果详情（GET /datasources/{id}/cleaned-data/{data_id}）。
 * @param {string} datasourceId
 * @param {string} dataId
 * @returns {Promise<Object>}
 */
export async function getCleanedData(datasourceId, dataId) {
  const { data } = await apiClient.get(endpoints.datasources.cleanedDataById(datasourceId, dataId))
  return data
}

/**
 * 人工复核/修正单条清洗结果（PATCH /datasources/{id}/cleaned-data/{data_id}）。
 * @param {string} datasourceId
 * @param {string} dataId
 * @param {Object} payload user_message/ai_response/quality_score/review_status/review_note/issues
 * @returns {Promise<Object>}
 */
export async function reviewCleanedData(datasourceId, dataId, payload) {
  const { data } = await apiClient.patch(
    endpoints.datasources.cleanedDataById(datasourceId, dataId),
    payload
  )
  return data
}

/**
 * 批量更新清洗结果审核状态（POST /datasources/{id}/cleaned-data/batch-review）。
 * @param {string} datasourceId
 * @param {{ ids: string[], review_status: 'pending'|'approved'|'discarded', review_note?: string }} payload
 * @returns {Promise<{ updated_count: number, review_status: string }>}
 */
export async function batchReviewCleanedData(datasourceId, payload) {
  const { data } = await apiClient.post(
    endpoints.datasources.cleanedDataBatchReview(datasourceId),
    payload
  )
  return data
}

/**
 * 获取清洗人工筛选进度与三区分流统计（GET /datasources/{id}/cleaned-data/review-summary）。
 * @param {string} datasourceId
 * @returns {Promise<{ total: number, pending: number, approved: number, discarded: number, triage: { green: number, gray: number, red: number }, triage_pending: { green: number, gray: number, red: number } }>}
 */
export async function getCleanedDataReviewSummary(datasourceId) {
  const { data } = await apiClient.get(endpoints.datasources.cleanedDataReviewSummary(datasourceId))
  return data
}

/**
 * 按当前筛选条件一键批量通过 / 丢弃清洗结果（POST /datasources/{id}/cleaned-data/batch-review-by-filter）。
 * @param {string} datasourceId
 * @param {Object} payload
 * @returns {Promise<{ updated_count: number, review_status: string }>}
 */
export async function batchReviewCleanedDataByFilter(datasourceId, payload) {
  const { data } = await apiClient.post(
    endpoints.datasources.cleanedDataBatchReviewByFilter(datasourceId),
    payload
  )
  return data
}
