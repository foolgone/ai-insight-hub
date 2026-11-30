/**
 * 限流感知的 React Query 轮询间隔计算（P1）。
 * 遇到 429 时优先遵循响应头 Retry-After 退避，避免前端轮询继续撞限流。
 */

const MAX_BACKOFF_MS = 60000
const DEFAULT_429_MIN_MS = 15000

/**
 * 计算下一次轮询间隔（毫秒）；返回 false 表示暂停轮询。
 * @param {number} baseMs 正常轮询间隔（毫秒）
 * @param {any} query React Query 实例
 * @param {(data: any) => boolean} [shouldPoll] 可选的业务激活条件，默认始终轮询
 * @returns {number|false}
 */
export function pollIntervalWithRateLimit(baseMs, query, shouldPoll) {
  if (typeof shouldPoll === 'function' && !shouldPoll(query?.state?.data)) {
    return false
  }
  const error = query?.state?.error
  if (error?.status === 429) {
    const retryAfterSec = Number(error.retryAfter)
    if (Number.isFinite(retryAfterSec) && retryAfterSec > 0) {
      return Math.min(Math.max(baseMs * 2, Math.ceil(retryAfterSec) * 1000), MAX_BACKOFF_MS)
    }
    return Math.min(Math.max(baseMs * 3, DEFAULT_429_MIN_MS), MAX_BACKOFF_MS)
  }
  return baseMs
}
