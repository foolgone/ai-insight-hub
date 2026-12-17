import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { apiClient, ensureFreshAccessToken } from './client'
import { openCredentialModal } from '../lib/credentialGate'
import { getAccessToken } from '../lib/token'
import {
  cancelCopilotAction,
  clearCopilotSession,
  confirmCopilotAction,
  getCopilotConfig,
  getCopilotSession,
  streamCopilotMessage,
  updateCopilotConfig,
} from './copilot'

vi.mock('./client', async importOriginal => {
  const actual = await importOriginal()
  return {
    ...actual,
    ensureFreshAccessToken: vi.fn(),
  }
})

vi.mock('../lib/credentialGate', () => ({
  openCredentialModal: vi.fn(),
}))

vi.mock('../lib/token', () => ({
  getAccessToken: vi.fn(),
}))

function createSseStream(chunks) {
  const encoder = new TextEncoder()
  return new ReadableStream({
    start(controller) {
      chunks.forEach(chunk => controller.enqueue(encoder.encode(chunk)))
      controller.close()
    },
  })
}

describe('copilot API', () => {
  const ORIGINAL_ADAPTER = apiClient.defaults.adapter
  const ORIGINAL_FETCH = globalThis.fetch
  let lastConfig

  beforeEach(() => {
    vi.clearAllMocks()
    lastConfig = null
    apiClient.defaults.adapter = async config => {
      lastConfig = config
      return { data: { ok: true }, status: 200, statusText: 'OK', headers: {}, config }
    }
    getAccessToken.mockReturnValue('token-1')
  })

  afterEach(() => {
    apiClient.defaults.adapter = ORIGINAL_ADAPTER
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('读写 Copilot 配置、读取/清空作用域会话', async () => {
    await getCopilotConfig()
    expect(lastConfig.url).toBe('/copilot/config')
    expect(lastConfig.method).toBe('get')

    await updateCopilotConfig({ sample_limit: 25 })
    expect(lastConfig.url).toBe('/copilot/config')
    expect(lastConfig.method).toBe('put')
    expect(JSON.parse(lastConfig.data)).toEqual({ sample_limit: 25 })

    await getCopilotSession('cleaning_datasource', 'ds-1')
    expect(lastConfig.url).toBe('/copilot/sessions/cleaning_datasource/ds-1')
    expect(lastConfig.params).toBeUndefined()

    await getCopilotSession('rag_run', 'run-1', { compareRunId: 'run-0' })
    expect(lastConfig.url).toBe('/copilot/sessions/rag_run/run-1')
    expect(lastConfig.params).toEqual({ compare_run_id: 'run-0' })

    await clearCopilotSession('rag_run', 'run-1')
    expect(lastConfig.url).toBe('/copilot/sessions/rag_run/run-1')
    expect(lastConfig.method).toBe('delete')

    await confirmCopilotAction('act-1', { top_k: 10 })
    expect(lastConfig.url).toBe('/copilot/actions/act-1/confirm')
    expect(lastConfig.method).toBe('post')
    expect(JSON.parse(lastConfig.data)).toEqual({ payload_override: { top_k: 10 } })

    await cancelCopilotAction('act-2')
    expect(lastConfig.url).toBe('/copilot/actions/act-2/cancel')
    expect(lastConfig.method).toBe('post')
  })

  it('streamCopilotMessage 解析 JSON 与纯文本 SSE 事件并支持空 body', async () => {
    const events = []
    globalThis.fetch = vi.fn().mockResolvedValueOnce({
      ok: true,
      status: 200,
      body: createSseStream([
        'event: token\ndata: {"text":"你好"}\n\n',
        'event: note\ndata: plain text chunk\n\n',
        ': keep-alive\n\n',
      ]),
    })

    await streamCopilotMessage(
      'rag_run',
      'run-1',
      { content: '分析结果' },
      { onEvent: evt => events.push(evt) }
    )

    expect(globalThis.fetch).toHaveBeenCalledWith(
      '/api/v1/copilot/sessions/rag_run/run-1/messages',
      expect.objectContaining({
        method: 'POST',
        headers: expect.objectContaining({
          Authorization: 'Bearer token-1',
          Accept: 'text/event-stream',
        }),
      })
    )
    expect(events).toEqual([
      { event: 'token', data: { text: '你好' } },
      { event: 'note', data: { text: 'plain text chunk' } },
    ])

    globalThis.fetch = vi.fn().mockResolvedValueOnce({ ok: true, status: 200, body: null })
    await expect(
      streamCopilotMessage('rag_run', 'run-1', { content: '空流' })
    ).resolves.toBeUndefined()
  })

  it('streamCopilotMessage 在 401 时刷新令牌并重试一次', async () => {
    ensureFreshAccessToken.mockResolvedValueOnce('token-refreshed')
    globalThis.fetch = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, status: 401 })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        body: createSseStream(['event: done\ndata: {"content":"ok"}\n\n']),
      })

    const onEvent = vi.fn()
    await streamCopilotMessage('rag_run', 'run-1', { content: '重试' }, { onEvent })

    expect(ensureFreshAccessToken).toHaveBeenCalledTimes(1)
    expect(globalThis.fetch).toHaveBeenCalledTimes(2)
    expect(globalThis.fetch.mock.calls[1][1].headers.Authorization).toBe('Bearer token-refreshed')
    expect(onEvent).toHaveBeenCalledWith({ event: 'done', data: { content: 'ok' } })
  })

  it('streamCopilotMessage 在 428 时打开 BYOK 弹窗，在非 JSON 500 时抛出兜底错误', async () => {
    globalThis.fetch = vi.fn().mockResolvedValueOnce({
      ok: false,
      status: 428,
      json: async () => ({
        error: { code: 'LLM_CREDENTIAL_NOT_CONFIGURED', message: '请先配置 API Key' },
      }),
    })

    await expect(
      streamCopilotMessage('rag_run', 'run-1', { content: '触发428' })
    ).rejects.toMatchObject({
      message: '请先配置 API Key',
      response: { status: 428 },
    })
    expect(openCredentialModal).toHaveBeenCalledTimes(1)

    globalThis.fetch = vi.fn().mockResolvedValueOnce({
      ok: false,
      status: 500,
      json: async () => {
        throw new Error('invalid json')
      },
    })

    await expect(
      streamCopilotMessage('rag_run', 'run-1', { content: '触发500' })
    ).rejects.toMatchObject({
      message: '请求失败（500）',
      response: { status: 500, data: null },
    })
  })
})
