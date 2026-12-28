import { useEffect, useRef, useState } from 'react'
import clsx from 'clsx'
import { NavLink, useLocation } from 'react-router-dom'
import {
  LuActivity,
  LuBookOpen,
  LuChevronDown,
  LuChevronLeft,
  LuChevronRight,
  LuClipboardCheck,
  LuDatabase,
  LuFileText,
  LuFilter,
  LuFlaskConical,
  LuLayoutDashboard,
  LuLightbulb,
  LuListChecks,
  LuPlay,
  LuSettings,
  LuShieldCheck,
  LuWand2,
} from 'react-icons/lu'
import { useMediaQuery } from '../../hooks/useMediaQuery'
import { usePermissions } from '../../hooks/usePermissions'
import { preloadRouteByPath } from '../../lib/routeComponents'
import { useUiStore } from '../../stores/uiStore'

const TOP_ITEMS = [
  { key: 'dashboard', label: '数据概览', path: '/dashboard', icon: LuLayoutDashboard },
]

const MENU_GROUPS = [
  {
    key: 'prep',
    label: '考题准备',
    items: [
      { key: 'datasources', label: '数据源管理', path: '/data-sources', icon: LuDatabase },
      {
        key: 'cleaning',
        label: '数据清洗',
        path: '/data-cleaning',
        icon: LuWand2,
        end: true,
        excludePrefix: '/data-cleaning/review',
      },
      {
        key: 'cleaned-review',
        label: '清洗结果与人工筛选',
        path: '/data-cleaning/review',
        icon: LuFilter,
      },
      { key: 'qa-datasets', label: 'QA 数据集', path: '/qa-datasets', icon: LuListChecks },
    ],
  },
  {
    key: 'rag',
    label: 'RAG 体检与优化',
    items: [
      {
        key: 'rag',
        label: 'RAG 评测',
        path: '/rag-evaluations',
        icon: LuFlaskConical,
        excludePrefix: '/rag-evaluations/playground',
      },
      {
        key: 'rag-playground',
        label: '单题调试',
        path: '/rag-evaluations/playground',
        icon: LuPlay,
      },
      { key: 'observability', label: '监控与链路', path: '/observability', icon: LuActivity },
      { key: 'reports', label: '报告中心', path: '/reports', icon: LuFileText },
    ],
  },
  {
    key: 'quality',
    label: '历史业务质检',
    items: [
      { key: 'quality', label: '质量评估', path: '/quality-assessment', icon: LuClipboardCheck },
      { key: 'insights', label: '对话洞察', path: '/insights', icon: LuLightbulb },
    ],
  },
  {
    key: 'demo-system',
    label: '内置示范与系统',
    collapsible: true,
    items: [
      {
        key: 'knowledge',
        label: '知识库',
        path: '/knowledge-base',
        icon: LuBookOpen,
        badge: '示范',
      },
      {
        key: 'audit-logs',
        label: '审计日志',
        path: '/audit-logs',
        icon: LuShieldCheck,
        adminOnly: true,
      },
      {
        key: 'settings',
        label: '账号与设置',
        path: '/settings',
        icon: LuSettings,
      },
    ],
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
  const [collapsedGroups, setCollapsedGroups] = useState({})
  const navRef = useRef(null)

  const toggleGroup = key => {
    setCollapsedGroups(prev => ({ ...prev, [key]: !prev[key] }))
  }

  useEffect(() => {
    if (isMobile) closeMobile()
  }, [isMobile, pathname, closeMobile])

  // 若当前路由落在可折叠分组内，自动展开该分组确保导航项可达
  useEffect(() => {
    const matchedGroup = MENU_GROUPS.find(
      group =>
        group.collapsible &&
        group.items.some(item => pathname === item.path || pathname.startsWith(`${item.path}/`))
    )
    if (matchedGroup) {
      setCollapsedGroups(prev =>
        prev[matchedGroup.key] ? { ...prev, [matchedGroup.key]: false } : prev
      )
    }
  }, [pathname])

  // 矮视口下自动将当前激活的导航项滚入可视区域
  useEffect(() => {
    const activeEl = navRef.current?.querySelector('[aria-current="page"]')
    if (activeEl && typeof activeEl.scrollIntoView === 'function') {
      activeEl.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    }
  }, [pathname, collapsed, isMobile, mobileOpen, collapsedGroups])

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
            : clsx('sticky top-0 h-screen overflow-hidden', collapsed ? 'w-16' : 'w-60')
        )}
      >
        <div
          className={clsx(
            'flex h-16 shrink-0 items-center gap-3 border-b border-gray-100 px-4',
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
                RAG 体检与对话洞察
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

        <nav
          ref={navRef}
          aria-label="主菜单"
          className="min-h-0 flex-1 overflow-y-auto overscroll-contain py-3"
        >
          <div className="space-y-1 px-2.5">
            {TOP_ITEMS.map(item => {
              const Icon = item.icon
              return (
                <NavLink
                  key={item.key}
                  to={item.path}
                  end={item.path === '/dashboard'}
                  title={item.label}
                  onMouseEnter={() => preloadRouteByPath(item.path)}
                  onFocus={() => preloadRouteByPath(item.path)}
                  className={({ isActive }) =>
                    clsx(
                      'relative flex h-9 items-center gap-3 rounded-lg px-3 text-[13px] transition-colors',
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

          {MENU_GROUPS.map(group => {
            const visibleItems = group.items.filter(item => !item.adminOnly || isAdmin)
            if (visibleItems.length === 0) return null
            const isGroupCollapsed = Boolean(group.collapsible && collapsedGroups[group.key])
            return (
              <div key={group.key} className="mt-3">
                {showLabel ? (
                  group.collapsible ? (
                    <button
                      type="button"
                      onClick={() => toggleGroup(group.key)}
                      aria-expanded={!isGroupCollapsed}
                      className="flex w-full items-center justify-between px-4 py-1.5 text-left text-[11px] font-medium tracking-wider text-gray-400 transition-colors hover:text-gray-700"
                    >
                      <span>{group.label}</span>
                      <LuChevronDown
                        className={clsx(
                          'h-3.5 w-3.5 transition-transform',
                          isGroupCollapsed && '-rotate-90'
                        )}
                        aria-hidden="true"
                      />
                    </button>
                  ) : (
                    <p className="px-4 py-1.5 text-[11px] font-medium tracking-wider text-gray-400">
                      {group.label}
                    </p>
                  )
                ) : (
                  <div className="mx-3 my-2 border-t border-gray-100" aria-hidden="true" />
                )}

                {!showLabel || !isGroupCollapsed ? (
                  <div className="space-y-0.5 px-2.5">
                    {visibleItems.map(item => {
                      const Icon = item.icon
                      const excluded = Boolean(
                        item.excludePrefix && pathname.startsWith(item.excludePrefix)
                      )
                      return (
                        <NavLink
                          key={item.key}
                          to={item.path}
                          end={item.end}
                          title={item.label}
                          onMouseEnter={() => preloadRouteByPath(item.path)}
                          onFocus={() => preloadRouteByPath(item.path)}
                          className={({ isActive }) => {
                            const active = isActive && !excluded
                            return clsx(
                              'relative flex h-9 items-center gap-3 rounded-lg px-3 text-[13px] transition-colors',
                              active
                                ? 'bg-primary-50 font-medium text-primary-600'
                                : 'text-gray-600 hover:bg-gray-100/80 hover:text-gray-900'
                            )
                          }}
                        >
                          {({ isActive }) => {
                            const active = isActive && !excluded
                            return (
                              <>
                                <Icon
                                  className={clsx(
                                    'h-4 w-4 shrink-0',
                                    active ? 'text-primary-500' : 'text-gray-400'
                                  )}
                                  aria-hidden="true"
                                />
                                {showLabel ? <span className="truncate">{item.label}</span> : null}
                                {showLabel && item.badge ? (
                                  <span
                                    aria-hidden="true"
                                    className="ml-auto rounded bg-gray-100 px-1.5 py-0.5 text-[10px] font-normal text-gray-500"
                                  >
                                    {item.badge}
                                  </span>
                                ) : null}
                              </>
                            )
                          }}
                        </NavLink>
                      )
                    })}
                  </div>
                ) : null}
              </div>
            )
          })}
        </nav>

        {!isMobile ? (
          <div className="shrink-0 border-t border-gray-100 p-2.5">
            <button
              type="button"
              onClick={toggleSidebar}
              title={collapsed ? '展开侧边栏' : '折叠侧边栏'}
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
