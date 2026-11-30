import { describe, expect, it } from 'vitest'
import { pollIntervalWithRateLimit } from './polling'
import { getErrorMessage } from './errorMessages'

describe('pollIntervalWithRateLimit & 429 message', () => {
  it('正常态返回基础轮询间隔；不满足条件时停止轮询', () => {
    const query = { state: { data: { status: 'running' }, error: null } }
    expect(pollIntervalWithRateLimit(5000, query)).toBe(5000)
    expect(pollIntervalWithRateLimit(5000, query, data => data?.status === 'running')).toBe(5000)
    expect(pollIntervalWithRateLimit(5000, query, data => data?.status === 'queued')).toBe(false)
  })

  it('429 带 Retry-After 时按响应头退避并封顶 60s', () => {
    const queryWithHeader = { state: { data: null, error: { status: 429, retryAfter: 20 } } }
    expect(pollIntervalWithRateLimit(5000, queryWithHeader)).toBe(20000)

    const queryHugeHeader = { state: { data: null, error: { status: 429, retryAfter: 120 } } }
    expect(pollIntervalWithRateLimit(5000, queryHugeHeader)).toBe(60000)
  })

  it('429 无 Retry-After 时按倍数退避（至少 15s）', () => {
    const queryNoHeader = { state: { data: null, error: { status: 429, retryAfter: null } } }
    expect(pollIntervalWithRateLimit(3000, queryNoHeader)).toBe(15000)
    expect(pollIntervalWithRateLimit(30000, queryNoHeader)).toBe(60000)
  })

  it('429 错误文案在有 retryAfter 时给出等待秒数，无 retryAfter 时保持默认文案', () => {
    expect(getErrorMessage({ status: 429, code: 'RATE_LIMIT_EXCEEDED', retryAfter: 12 })).toBe(
      '请求过于频繁，请在 12 秒后再试'
    )
    expect(getErrorMessage({ status: 429, code: 'UNKNOWN', retryAfter: 5.2 })).toBe(
      '请求过于频繁，请在 6 秒后再试'
    )
    expect(getErrorMessage({ status: 429, code: 'UNKNOWN' })).toBe('请求过于频繁，请稍后再试')
  })
})
