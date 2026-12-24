import { LuAlertCircle } from 'react-icons/lu'
import { useInRouterContext, useNavigate } from 'react-router-dom'
import { Button } from '../Button'
import { getErrorMessage } from '../../lib/errorMessages'
import { PageLoading } from './PageLoading'

function RouterBackToOverviewButton() {
  const navigate = useNavigate()
  return (
    <Button variant="outline" onClick={() => navigate('/dashboard')}>
      返回概览
    </Button>
  )
}

function BackToOverviewButton() {
  const inRouter = useInRouterContext()
  if (inRouter) return <RouterBackToOverviewButton />
  return (
    <a
      href="/dashboard"
      className="inline-flex h-10 items-center justify-center rounded-lg border border-gray-300 bg-white px-4 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2"
    >
      返回概览
    </a>
  )
}

/**
 * 列表/详情通用异步状态：loading / error / empty / 内容（F-105）。
 * @param {{
 *   loading?: boolean,
 *   error?: any,
 *   isEmpty?: boolean,
 *   emptyText?: string,
 *   loadingFallback?: React.ReactNode,
 *   skeleton?: 'spinner' | 'list' | 'metrics' | 'form',
 *   hideHeader?: boolean,
 *   loadingLabel?: string,
 *   showOverviewAction?: boolean,
 *   onRetry?: () => void,
 *   children?: React.ReactNode,
 * }} props
 */
export function AsyncState({
  loading = false,
  error = null,
  isEmpty = false,
  emptyText = '暂无数据',
  loadingFallback,
  skeleton = 'list',
  hideHeader = true,
  loadingLabel = '加载中...',
  showOverviewAction = true,
  onRetry,
  children,
}) {
  if (loading) {
    return (
      loadingFallback || (
        <PageLoading
          variant={skeleton}
          hideHeader={hideHeader}
          label={loadingLabel}
          onRetry={onRetry}
        />
      )
    )
  }

  if (error) {
    return (
      <div
        role="alert"
        className="flex flex-col items-center justify-center gap-4 rounded-xl border border-error-200 bg-white px-6 py-10 text-center shadow-sm"
      >
        <span
          className="grid h-11 w-11 place-items-center rounded-full bg-error-50 text-error-600"
          aria-hidden="true"
        >
          <LuAlertCircle className="h-5 w-5" />
        </span>
        <div className="space-y-1">
          <p className="text-base font-semibold text-gray-900">页面数据加载失败</p>
          <p className="text-sm text-gray-600">{getErrorMessage(error)}</p>
        </div>
        <div className="flex flex-wrap items-center justify-center gap-2.5">
          {onRetry ? (
            <Button variant="primary" onClick={onRetry}>
              重试
            </Button>
          ) : null}
          {showOverviewAction ? <BackToOverviewButton /> : null}
        </div>
      </div>
    )
  }

  if (isEmpty) {
    return (
      <div className="rounded-xl border border-dashed border-gray-300 bg-white p-10 text-center text-sm text-gray-500">
        {emptyText}
      </div>
    )
  }

  return children
}
