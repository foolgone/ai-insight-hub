import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { apiClient } from './client'
import {
  createRagTarget,
  deleteRagTarget,
  getRagTarget,
  listRagTargetPresets,
  listRagTargets,
  testRagTarget,
  testRagTargetDraft,
  updateRagTarget,
} from './ragTargets'

const ORIGINAL_ADAPTER = apiClient.defaults.adapter

describe('ragTargets API', () => {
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

  it('presets / list / detail / create / update / delete / test 路径与方法正确', async () => {
    await listRagTargetPresets()
    expect(lastConfig.url).toBe('/rag/targets/presets')
    expect(lastConfig.method).toBe('get')

    await listRagTargets({ env_tag: 'staging', page: 1 })
    expect(lastConfig.url).toBe('/rag/targets')
    expect(lastConfig.params).toEqual({ env_tag: 'staging', page: 1 })

    await getRagTarget('t-1')
    expect(lastConfig.url).toBe('/rag/targets/t-1')

    await createRagTarget({ name: 'Dify Bot', endpoint_url: 'https://bot.example.com/chat' })
    expect(lastConfig.url).toBe('/rag/targets')
    expect(lastConfig.method).toBe('post')

    await updateRagTarget('t-1', { name: 'Dify Bot v2' })
    expect(lastConfig.url).toBe('/rag/targets/t-1')
    expect(lastConfig.method).toBe('put')

    await deleteRagTarget('t-1')
    expect(lastConfig.url).toBe('/rag/targets/t-1')
    expect(lastConfig.method).toBe('delete')

    await testRagTargetDraft({ endpoint_url: 'https://bot.example.com/chat', query: '测试' })
    expect(lastConfig.url).toBe('/rag/targets/test-draft')
    expect(lastConfig.method).toBe('post')

    await testRagTarget('t-1', { query: '退货政策？' })
    expect(lastConfig.url).toBe('/rag/targets/t-1/test')
    expect(lastConfig.method).toBe('post')
  })
})
