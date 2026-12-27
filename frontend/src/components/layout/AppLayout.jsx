import { Suspense, lazy } from 'react'
import { Outlet, useLocation } from 'react-router-dom'
import { Header } from './Header'
import { Sidebar } from './Sidebar'
import { ErrorBoundary } from '../common/ErrorBoundary'
import { PageLoading } from '../common/PageLoading'
import { getRouteSkeletonVariant } from '../../lib/routeSkeleton'

const APIKeyModalHost = lazy(() =>
  import('../APIKeyModal').then(mod => ({ default: mod.APIKeyModalHost }))
)

/**
 * 应用主布局（03 §1.1）：Header + Sidebar + 内容区 + 全局凭据弹窗宿主（BYOK D11）。
 *
 * Suspense 必须放在内容区内部：路由懒加载时只替换 <Outlet />，
 * 侧栏与页头保持挂载，避免整页闪空（顶层 Suspense 会把布局一起卸载）。
 */
export function AppLayout() {
  const { pathname } = useLocation()

  return (
    <div className="flex min-h-screen bg-gray-50">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Header />
        <main className="min-w-0 flex-1">
          <div className="mx-auto w-full max-w-[1440px] px-4 py-6 md:px-8 md:py-10 lg:px-10">
            <Suspense
              key={pathname}
              fallback={
                <PageLoading variant={getRouteSkeletonVariant(pathname)} label="正在加载页面..." />
              }
            >
              <div key={pathname} className="animate-fade-in-up">
                <ErrorBoundary resetKey={pathname} compact>
                  <Outlet />
                </ErrorBoundary>
              </div>
            </Suspense>
          </div>
        </main>
      </div>
      <Suspense fallback={null}>
        <APIKeyModalHost />
      </Suspense>
    </div>
  )
}
