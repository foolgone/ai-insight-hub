import { Suspense } from 'react'
import { Outlet, useLocation } from 'react-router-dom'
import { MotionConfig, motion } from 'framer-motion'
import { Header } from './Header'
import { Sidebar } from './Sidebar'
import { ErrorBoundary } from '../common/ErrorBoundary'
import { PageLoading } from '../common/PageLoading'
import { APIKeyModalHost } from '../APIKeyModal'
import { getRouteSkeletonVariant } from '../../lib/routeSkeleton'

/**
 * 应用主布局（03 §1.1）：Header + Sidebar + 内容区 + 全局凭据弹窗宿主（BYOK D11）。
 *
 * Suspense 必须放在内容区内部：路由懒加载时只替换 <Outlet />，
 * 侧栏与页头保持挂载，避免整页闪空（顶层 Suspense 会把布局一起卸载）。
 */
export function AppLayout() {
  const { pathname } = useLocation()

  return (
    <MotionConfig reducedMotion="user">
      <div className="flex min-h-screen bg-gray-50">
        <Sidebar />
        <div className="flex min-w-0 flex-1 flex-col">
          <Header />
          <main className="min-w-0 flex-1">
            <div className="mx-auto w-full max-w-[1440px] px-4 py-6 md:px-8 md:py-10 lg:px-10">
              <Suspense
                key={pathname}
                fallback={
                  <PageLoading
                    variant={getRouteSkeletonVariant(pathname)}
                    label="正在加载页面..."
                  />
                }
              >
                <motion.div
                  key={pathname}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.18, ease: 'easeOut' }}
                >
                  <ErrorBoundary resetKey={pathname} compact>
                    <Outlet />
                  </ErrorBoundary>
                </motion.div>
              </Suspense>
            </div>
          </main>
        </div>
        <APIKeyModalHost />
      </div>
    </MotionConfig>
  )
}
