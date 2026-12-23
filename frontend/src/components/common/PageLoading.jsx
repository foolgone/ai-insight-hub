import { useEffect, useState } from 'react'

/**
 * 页面级加载态（F-105）：支持紧凑内联与全屏品牌骨架屏，以及超时重试入口。
 * @param {{
 *   label?: string,
 *   fullscreen?: boolean,
 *   timeoutMs?: number,
 *   onRetry?: () => void,
 * }} props
 */
export function PageLoading({
  label = '加载中...',
  fullscreen = false,
  timeoutMs = 10000,
  onRetry,
}) {
  const [timedOut, setTimedOut] = useState(false)

  useEffect(() => {
    setTimedOut(false)
    if (!timeoutMs || timeoutMs <= 0) return undefined
    const timer = window.setTimeout(() => setTimedOut(true), timeoutMs)
    return () => window.clearTimeout(timer)
  }, [timeoutMs])

  const handleRetry = () => {
    if (typeof onRetry === 'function') {
      onRetry()
      return
    }
    window.location.reload()
  }

  const timeoutNotice = timedOut ? (
    <div className="mt-4 rounded-lg border border-warning-200 bg-warning-50 px-4 py-3 text-center">
      <p className="text-xs font-medium text-warning-800">
        加载耗时较长，请检查网络连接或稍后重试。
      </p>
      <button
        type="button"
        onClick={handleRetry}
        className="mt-2.5 inline-flex items-center justify-center rounded-lg bg-primary-600 px-3.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-primary-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2"
      >
        重新加载
      </button>
    </div>
  ) : null

  if (fullscreen) {
    return (
      <div
        role="status"
        aria-live="polite"
        className="flex min-h-screen w-full items-center justify-center bg-gray-50 px-6 py-10"
      >
        <div className="w-full max-w-[420px] rounded-2xl border border-gray-200 bg-white p-8 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-primary-600 font-display text-[13px] font-semibold leading-none text-white shadow-sm">
              AI
            </div>
            <div>
              <p className="font-display text-[15px] font-semibold leading-tight text-gray-900">
                AI Insight Hub
              </p>
              <p className="mt-0.5 text-xs text-gray-600">智能对话洞察与 RAG 体检工作台</p>
            </div>
          </div>

          <div className="mt-7 space-y-3" aria-hidden="true">
            <div className="h-3 w-2/5 animate-pulse rounded bg-gray-200" />
            <div className="h-10 w-full animate-pulse rounded-lg bg-gray-100" />
            <div className="h-10 w-full animate-pulse rounded-lg bg-gray-100" />
            <div className="h-9 w-full animate-pulse rounded-lg bg-primary-100" />
          </div>

          <p className="mt-5 text-center text-xs font-medium text-gray-600">{label}</p>
          {timeoutNotice}
        </div>
      </div>
    )
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className="flex min-h-[200px] flex-col items-center justify-center gap-3 px-4 text-sm text-gray-600"
    >
      <span
        className="h-6 w-6 animate-spin rounded-full border-2 border-primary-600 border-t-transparent"
        aria-hidden="true"
      />
      <span>{label}</span>
      {timeoutNotice}
    </div>
  )
}
