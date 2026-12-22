import { apiClient } from './client'
import { endpoints } from './endpoints'

/**
 * 数据源列表（GET /datasources）。
 * @param {{ page?: number, limit?: number, status?: string, type?: string, sort?: string }} [params]
 * @returns {Promise<{ items: Object[], pagination: Object }>}
 */
export async function listDataSources(params = {}) {
  const { data } = await apiClient.get(endpoints.datasources.root, { params })
  return data
}

/**
 * 数据源详情（GET /datasources/{id}）。
 * @param {string} id
 * @returns {Promise<Object>}
 */
export async function getDataSource(id) {
  const { data } = await apiClient.get(endpoints.datasources.byId(id))
  return data
}

/**
 * 创建数据源（POST /datasources，201）。
 * @param {{ name: string, description?: string, type: string, config?: Object }} payload
 * @returns {Promise<Object>}
 */
export async function createDataSource(payload) {
  const { data } = await apiClient.post(endpoints.datasources.root, payload)
  return data
}

/**
 * 更新数据源（PATCH /datasources/{id}，局部更新）。
 * @param {string} id
 * @param {Object} payload
 * @returns {Promise<Object>}
 */
export async function updateDataSource(id, payload) {
  const { data } = await apiClient.patch(endpoints.datasources.byId(id), payload)
  return data
}

/**
 * 删除数据源（DELETE /datasources/{id}，默认软删，force=true 物理删除）。
 * @param {string} id
 * @param {{ force?: boolean }} [options]
 * @returns {Promise<{ message: string, deleted_records: number }>}
 */
export async function deleteDataSource(id, { force = false } = {}) {
  const { data } = await apiClient.delete(endpoints.datasources.byId(id), {
    params: force ? { force: true } : undefined,
  })
  return data
}

/**
 * 上传数据文件（POST /datasources/{id}/upload，202）。
 * 大文件（≤100MB）传输可能超过默认 30s 超时，这里单独放宽到 10 分钟。
 * @param {string} id
 * @param {File} file CSV/JSON/XLSX/TXT/音视频，≤100MB
 * @returns {Promise<{ task_id: string, status: string, message: string, file_info: Object }>}
 */
export async function uploadDataSourceFile(id, file, onProgress) {
  const formData = new FormData()
  formData.append('file', file)
  const { data } = await apiClient.post(endpoints.datasources.upload(id), formData, {
    timeout: 10 * 60 * 1000,
    // 大文件上传进度（#4）：用于弹窗里的进度条，避免只转圈
    onUploadProgress: event => {
      if (!onProgress) return
      const total = event.total || file.size || 0
      onProgress(total ? Math.min(100, Math.round((event.loaded / total) * 100)) : 0)
    },
  })
  return data
}

/**
 * 上传文件列表（含转写 / 切分状态）。
 * @param {string} id 数据源 ID
 */
export async function listRawData(id) {
  const { data } = await apiClient.get(endpoints.datasources.rawData(id))
  return data
}

/**
 * 对已转写文件重新切分（202）。
 * @param {string} id 数据源 ID
 * @param {string} rawId 文件（raw_data）ID
 */
export async function structureRawData(id, rawId) {
  const { data } = await apiClient.post(endpoints.datasources.rawDataStructure(id, rawId))
  return data
}

function parseFilenameFromDisposition(header, fallback) {
  if (!header) return fallback
  const utf8Match = /filename\*=UTF-8''([^;\n]+)/i.exec(header)
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1].trim().replace(/^"|"$/g, ''))
    } catch {
      // ignore malformed encoding and fall back to filename=
    }
  }
  const plainMatch = /filename="([^"]+)"|filename=([^;\n]+)/i.exec(header)
  const raw = plainMatch?.[1] || plainMatch?.[2]
  return raw ? raw.trim() : fallback
}

/**
 * 按自定义模板、字段与筛选条件导出清洗结果（POST /datasources/{id}/cleaned-data/export）。
 * @param {string} id 数据源 ID
 * @param {Object} [payload]
 * @returns {Promise<{ blob: Blob, filename: string }>}
 */
export async function exportCleanedData(id, payload = {}) {
  const fmt = payload.format || 'md'
  const fallbackName = `cleaned-data.${fmt}`
  const response = await apiClient.post(endpoints.datasources.cleanedDataExport(id), payload, {
    responseType: 'blob',
  })
  const disposition =
    response.headers?.['content-disposition'] ||
    (typeof response.headers?.get === 'function' ? response.headers.get('content-disposition') : '')
  const filename = parseFilenameFromDisposition(disposition, fallbackName)
  return { blob: response.data, filename }
}
