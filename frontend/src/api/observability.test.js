import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { apiClient } from './client'
import {
  getObservabilityOverview,
  getObservabilityTraceDetail,
  listObservabilityTraces,
  promoteTraceToDatasetItem,
} from './observability'

describe('observability API', () => {
  const ORIGINAL_ADAPTER = apiClient.defaults.adapter
  let lastConfig

  beforeEach(() => {
    lastConfig = null
    apiClient.defaults.adapter = async config => {
      lastConfig = config
      return { data: { ok: true }, status: 200, statusText: 'OK', headers: {}, config }
    }
  })

  afterEach(() => {
    apiClient.defaults.adapter = ORIGINAL_ADAPTER
  })

  it('overview / traces / traceDetail 请求路径与参数正确', async () => {
    await getObservabilityOverview({ hours: 168, latency_scope: 'agent' })
    expect(lastConfig.url).toBe('/observability/overview')
    expect(lastConfig.params).toEqual({ hours: 168, latency_scope: 'agent' })

    await listObservabilityTraces({ page: 1, limit: 20, rag_trace_id: 'rt-1' })
    expect(lastConfig.url).toBe('/observability/traces')
    expect(lastConfig.params).toEqual({ page: 1, limit: 20, rag_trace_id: 'rt-1' })

    await getObservabilityTraceDetail('trace-123')
    expect(lastConfig.url).toBe('/observability/traces/trace-123')

    await promoteTraceToDatasetItem('trace-123', {
      dataset_id: 'ds-1',
      rag_trace_id: 'rt-1',
      split: 'test',
    })
    expect(lastConfig.url).toBe('/observability/traces/trace-123/promote-dataset-item')
    expect(lastConfig.method).toBe('post')
    expect(JSON.parse(lastConfig.data)).toEqual({
      dataset_id: 'ds-1',
      rag_trace_id: 'rt-1',
      split: 'test',
    })
  })
})
