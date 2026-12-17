import { apiClient, ensureFreshAccessToken } from './client'
import { API_PREFIX, endpoints } from './endpoints'
import { openCredentialModal } from '../lib/credentialGate'
import { parseEventChunk } from '../lib/taskStream'
import { getAccessToken } from '../lib/token'

const BASE_URL = import.meta.env.VITE_API_BASE_URL || API_PREFIX

export async function getCopilotConfig() {
  const { data } = await apiClient.get(endpoints.copilot.config)
  return data
}

export async function updateCopilotConfig(payload) {
  const { data } = await apiClient.put(endpoints.copilot.config, payload)
  return data
}

export async function getCopilotSession(scopeType, scopeId, { compareRunId } = {}) {
  const params = compareRunId ? { compare_run_id: compareRunId } : undefined
  const { data } = await apiClient.get(endpoints.copilot.session(scopeType, scopeId), { params })
  return data
}

export async function clearCopilotSession(scopeType, scopeId) {
  await apiClient.delete(endpoints.copilot.session(scopeType, scopeId))
}

export async function confirmCopilotAction(actionId, payloadOverride = null) {
  const { data } = await apiClient.post(endpoints.copilot.confirmAction(actionId), {
    payload_override: payloadOverride,
  })
  return data
}

export async function cancelCopilotAction(actionId) {
  const { data } = await apiClient.post(endpoints.copilot.cancelAction(actionId))
  return data
}

/**
 * 发起多轮 Copilot SSE 对话；支持 401 单飞刷新与 428 触发 BYOK 弹窗。
 */
export async function streamCopilotMessage(scopeType, scopeId, payload, { onEvent, signal } = {}) {
  const url = `${BASE_URL}${endpoints.copilot.messages(scopeType, scopeId)}`
  const doFetch = token =>
    fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(payload),
      signal,
    })

  let response = await doFetch(getAccessToken())
  if (response.status === 401) {
    const refreshed = await ensureFreshAccessToken().catch(() => null)
    if (refreshed) {
      response = await doFetch(refreshed)
    }
  }

  if (!response.ok) {
    let errPayload = null
    try {
      errPayload = await response.json()
    } catch {
      errPayload = null
    }
    const apiErr = errPayload?.error
    if (response.status === 428 || apiErr?.code === 'LLM_CREDENTIAL_NOT_CONFIGURED') {
      openCredentialModal()
    }
    const error = new Error(apiErr?.message || `请求失败（${response.status}）`)
    error.response = { status: response.status, data: errPayload }
    throw error
  }

  const reader = response.body?.getReader()
  if (!reader) return
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  let done = false
  while (!done) {
    const chunk = await reader.read()
    done = Boolean(chunk.done)
    if (chunk.value) {
      buffer += decoder.decode(chunk.value, { stream: !done })
      const parts = buffer.split(/\r?\n\r?\n/)
      buffer = parts.pop() || ''
      for (const part of parts) {
        const parsed = parseEventChunk(part)
        if (!parsed) continue
        let jsonData = null
        try {
          jsonData = JSON.parse(parsed.data)
        } catch {
          jsonData = { text: parsed.data }
        }
        onEvent?.({ event: parsed.event, data: jsonData })
      }
    }
  }
}
