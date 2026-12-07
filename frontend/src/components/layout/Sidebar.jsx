import { useEffect } from 'react'
import clsx from 'clsx'
import { NavLink, useLocation } from 'react-router-dom'
import {
  LuActivity,
  LuBookOpen,
  LuChevronLeft,
  LuChevronRight,
  LuClipboardCheck,
  LuDatabase,
  LuFileText,
  LuFlaskConical,
  LuLayoutDashboard,
  LuLightbulb,
  LuListChecks,
  LuShieldCheck,
  LuWand2,
} from 'react-icons/lu'
import { useMediaQuery } from '../../hooks/useMediaQuery'
import { usePermissions } from '../../hooks/usePermissions'
import { useUiStore } from '../../stores/uiStore'

const MENU_ITEMS = [
  { key: 'dashboard', label: '数据概览', path: '/dashboard', icon: LuLayoutDashboard },
  { key: 'datasources', label: '数据源管理', path: '/data-sources', icon: LuDatabase },
  { key: 'cleaning', label: '数据清洗', path: '/data-cleaning', icon: LuWand2 },
  { key: 'quality', label: '质量评估', path: '/quality-assessment', icon: LuClipboardCheck },
  { key: 'insights', label: '对话洞察', path: '/insights', icon: LuLightbulb },
  { key: 'qa-datasets', label: 'QA 数据集', path: '/qa-datasets', icon: LuListChecks },
  { key: 'rag', label: 'RAG 评测', path: '/rag-evaluations', icon: LuFlaskConical },
  { key: 'observability', label: '监控与链路', path: '/observability', icon: LuActivity },
  { key: 'knowledge', label: '知识库', path: '/knowledge-base', icon: LuBookOpen },
  { key: 'reports', label: '报告中心', path: '/reports', icon: LuFileText },
  {
    key: 'audit-logs',
    label: '审计日志',
    path: '/audit-logs',
    icon: LuShieldCheck,
    adminOnly: true,
  },
]

/**
 * 侧边栏（编辑部风格）：墨色底、等宽分组标签、朱砂色激活线。
 * 桌面 240/64px 两态，移动端抽屉。
 */
export function Sidebar() {
  const isMobile = useMediaQuery('(max-width: 767px)')
  const { isAdmin } = usePermissions()
  const { pathname } = useLocation()
  const collapsed = useUiStore(state => state.sidebarCollapsed)
  const toggleSidebar = useUiStore(state => state.toggleSidebar)
  const mobileOpen = useUiStore(state => state.mobileSidebarOpen)
  const closeMobile = useUiStore(state => state.closeMobileSidebar)

  useEffect(() => {
    if (isMobile) closeMobile()
  }, [isMobile, pathname, closeMobile])

  const showLabel = isMobile || !collapsed
  const hiddenOnMobile = isMobile && !mobileOpen

  return (
    <>
      {isMobile && mobileOpen ? (
        <button
          type="button"
          aria-label="关闭菜单遮罩"
          className="fixed inset-0 z-30 bg-gray-900/50"
          onClick={closeMobile}
        />
      ) : null}
      <aside
        aria-label="侧边栏"
        aria-hidden={hiddenOnMobile ? true : undefined}
        inert={hiddenOnMobile ? '' : undefined}
        className={clsx(
          'flex shrink-0 flex-col border-r border-gray-200/90 bg-white text-gray-700 transition-all duration-300',
          isMobile
            ? clsx(
                'fixed inset-y-0 left-0 z-40 w-64 shadow-xl',
                mobileOpen ? 'translate-x-0' : '-translate-x-full'
              )
            : clsx('sticky top-0 h-screen', collapsed ? 'w-16' : 'w-60')
        )}
      >
        <div
          className={clsx(
            'flex h-16 items-center gap-3 border-b border-gray-100 px-4',
            !showLabel && 'justify-center px-0'
          )}
        >
          <div
            className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-primary-500 font-display text-[13px] font-semibold leading-none text-white shadow-sm"
            aria-hidden="true"
          >
            AI
          </div>
          {showLabel ? (
            <div className="min-w-0">
              <p className="truncate font-display text-[15px] font-semibold leading-tight text-gray-900">
                AI Insight Hub
              </p>
              <p className="mt-0.5 text-[10px] font-medium tracking-wide text-gray-400">
                Conversation Intelligence
              </p>
            </div>
          ) : null}
          {isMobile ? (
            <button
              type="button"
              aria-label="关闭菜单"
              className="ml-auto flex h-9 w-9 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-700"
              onClick={closeMobile}
            >
              <LuChevronLeft className="h-4 w-4" aria-hidden="true" />
            </button>
          ) : null}
        </div>

        <nav aria-label="主菜单" className="flex-1 overflow-y-auto py-4">
          {showLabel ? (
            <p className="px-4 pb-2 text-[11px] font-medium uppercase tracking-wider text-gray-400">
              Workspace
            </p>
          ) : null}
          <div className="space-y-1 px-2.5">
            {MENU_ITEMS.filter(item => !item.adminOnly || isAdmin).map(item => {
              const Icon = item.icon
              return (
                <NavLink
                  key={item.key}
                  to={item.path}
                  end={item.path === '/dashboard'}
                  title={item.label}
                  className={({ isActive }) =>
                    clsx(
                      'relative flex h-10 items-center gap-3 rounded-lg px-3 text-[13px] transition-colors',
                      isActive
                        ? 'bg-primary-50 font-medium text-primary-600'
                        : 'text-gray-600 hover:bg-gray-100/80 hover:text-gray-900'
                    )
                  }
                >
                  {({ isActive }) => (
                    <>
                      <Icon
                        className={clsx(
                          'h-4 w-4 shrink-0',
                          isActive ? 'text-primary-500' : 'text-gray-400'
                        )}
                        aria-hidden="true"
                      />
                      {showLabel ? <span className="truncate">{item.label}</span> : null}
                    </>
                  )}
                </NavLink>
              )
            })}
          </div>
        </nav>

        {!isMobile ? (
          <div className="shrink-0 border-t border-gray-100 p-2.5">
            <button
              type="button"
              onClick={toggleSidebar}
              aria-label={collapsed ? '展开侧边栏' : '折叠侧边栏'}
              aria-expanded={!collapsed}
              className="flex h-9 w-full items-center justify-center gap-2 rounded-lg text-xs font-medium text-gray-500 transition-colors hover:bg-gray-100 hover:text-gray-800"
            >
              {collapsed ? (
                <LuChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <>
                  <LuChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>收起</span>
                </>
              )}
            </button>
          </div>
        ) : null}
      </aside>
    </>
  )
}
