import { useEffect, useState } from 'react'

function SkeletonHeader() {
  return (
    <div
      className="flex flex-col gap-4 border-b border-gray-200 pb-5 xl:flex-row xl:items-end xl:justify-between"
      aria-hidden="true"
    >
      <div className="min-w-0 flex-1 space-y-2.5 sm:min-w-[280px]">
        <div className="h-3 w-28 animate-pulse rounded bg-gray-200" />
        <div className="h-8 w-52 animate-pulse rounded-lg bg-gray-200" />
        <div className="h-4 w-full max-w-[440px] animate-pulse rounded bg-gray-100" />
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <div className="h-10 w-24 animate-pulse rounded-lg bg-gray-100" />
        <div className="h-10 w-28 animate-pulse rounded-lg bg-gray-200" />
      </div>
    </div>
  )
}

function ListSkeletonBody() {
  return (
    <div
      className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm"
      aria-hidden="true"
    >
      <div className="divide-y divide-gray-100">
        {[0, 1, 2, 3].map(idx => (
          <div key={idx} className="flex items-center justify-between gap-4 px-5 py-4">
            <div className="min-w-0 flex-1 space-y-2">
              <div className="h-4 w-1/3 max-w-[220px] animate-pulse rounded bg-gray-200" />
              <div className="h-3 w-2/3 max-w-[420px] animate-pulse rounded bg-gray-100" />
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <div className="h-6 w-16 animate-pulse rounded-full bg-gray-100" />
              <div className="h-8 w-20 animate-pulse rounded-lg bg-gray-100" />
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

function MetricsSkeletonBody() {
  return (
    <div className="space-y-5" aria-hidden="true">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map(idx => (
          <div
            key={idx}
            className="space-y-3 rounded-xl border border-gray-200 bg-white p-5 shadow-sm"
          >
            <div className="h-3 w-24 animate-pulse rounded bg-gray-100" />
            <div className="h-8 w-20 animate-pulse rounded-lg bg-gray-200" />
            <div className="h-3 w-32 animate-pulse rounded bg-gray-100" />
          </div>
        ))}
      </div>
      <div className="rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
        <div className="mb-4 h-4 w-40 animate-pulse rounded bg-gray-200" />
        <div className="h-64 w-full animate-pulse rounded-lg bg-gray-100" />
      </div>
    </div>
  )
}

function FormSkeletonBody() {
  return (
    <div className="space-y-5" aria-hidden="true">
      {[0, 1].map(cardIdx => (
        <div
          key={cardIdx}
          className="space-y-4 rounded-xl border border-gray-200 bg-white p-6 shadow-sm"
        >
          <div className="h-4 w-32 animate-pulse rounded bg-gray-200" />
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <div className="h-3 w-20 animate-pulse rounded bg-gray-100" />
              <div className="h-10 w-full animate-pulse rounded-lg bg-gray-100" />
            </div>
            <div className="space-y-2">
              <div className="h-3 w-24 animate-pulse rounded bg-gray-100" />
              <div className="h-10 w-full animate-pulse rounded-lg bg-gray-100" />
            </div>
          </div>
          <div className="h-9 w-28 animate-pulse rounded-lg bg-gray-200" />
        </div>
      ))}
    </div>
  )
}

/**
 * 页面级加载态（F-105）：支持紧凑 spinner、全屏品牌骨架屏与工作台三套复用骨架屏（list / metrics / form）。
 * @param {{
 *   label?: string,
 *   fullscreen?: boolean,
 *   variant?: 'spinner' | 'list' | 'metrics' | 'form',
 *   hideHeader?: boolean,
 *   timeoutMs?: number,
 *   onRetry?: () => void,
 * }} props
 */
export function PageLoading({
  label = '加载中...',
  fullscreen = false,
  variant = 'spinner',
  hideHeader = false,
  timeoutMs,
  onRetry,
}) {
  const isSkeleton = variant === 'list' || variant === 'metrics' || variant === 'form'
  const effectiveTimeoutMs = timeoutMs !== undefined ? timeoutMs : isSkeleton ? 8000 : 10000
  const [timedOut, setTimedOut] = useState(false)

  useEffect(() => {
    setTimedOut(false)
    if (!effectiveTimeoutMs || effectiveTimeoutMs <= 0) return undefined
    const timer = window.setTimeout(() => setTimedOut(true), effectiveTimeoutMs)
    return () => window.clearTimeout(timer)
  }, [effectiveTimeoutMs])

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
        {isSkeleton
          ? '请求耗时较长，请检查网络或重试。'
          : '加载耗时较长，请检查网络连接或稍后重试。'}
      </p>
      <button
        type="button"
        onClick={handleRetry}
        className={
          isSkeleton
            ? 'mt-2.5 inline-flex items-center justify-center rounded-lg border border-warning-300 bg-white px-3.5 py-1.5 text-xs font-medium text-warning-900 transition-colors hover:bg-warning-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2'
            : 'mt-2.5 inline-flex items-center justify-center rounded-lg bg-primary-600 px-3.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-primary-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2'
        }
      >
        {isSkeleton ? '加载较慢，点此重试' : '重新加载'}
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

  if (isSkeleton) {
    return (
      <div
        role="status"
        aria-live="polite"
        data-testid={`page-skeleton-${variant}`}
        className="space-y-6"
      >
        <span className="sr-only">{label}</span>
        {hideHeader ? null : <SkeletonHeader />}
        {variant === 'metrics' ? <MetricsSkeletonBody /> : null}
        {variant === 'form' ? <FormSkeletonBody /> : null}
        {variant === 'list' ? <ListSkeletonBody /> : null}
        {timeoutNotice}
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
