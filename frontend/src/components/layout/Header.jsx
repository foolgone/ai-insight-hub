import { LuMenu } from 'react-icons/lu'
import { useLocation } from 'react-router-dom'
import { useUiStore } from '../../stores/uiStore'
import { Breadcrumb } from './Breadcrumb'
import { DataSourceSelector } from './DataSourceSelector'
import { UserMenu } from './UserMenu'

const NON_DATASOURCE_PREFIXES = ['/qa-datasets', '/rag-evaluations', '/audit-logs', '/settings']

/**
 * 顶部导航（编辑部风格）：纸色半透明页头、等宽面包屑、右侧数据源与用户菜单。
 */
export function Header() {
  const { pathname } = useLocation()
  const openMobileSidebar = useUiStore(state => state.openMobileSidebar)
  const showDatasourceSelector = !NON_DATASOURCE_PREFIXES.some(
    prefix => pathname === prefix || pathname.startsWith(`${prefix}/`)
  )

  return (
    <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-gray-200/80 bg-white/90 px-3 shadow-sm backdrop-blur-md md:h-16 md:px-8">
      <button
        type="button"
        aria-label="打开菜单"
        className="flex h-9 w-9 shrink-0 items-center justify-center text-gray-600 transition-colors hover:text-gray-900 md:hidden"
        onClick={openMobileSidebar}
      >
        <LuMenu className="h-5 w-5" aria-hidden="true" />
      </button>

      <div className="flex shrink-0 items-center gap-2 md:hidden">
        <div
          className="grid h-8 w-8 place-items-center rounded-lg bg-primary-500 font-display text-[12px] font-semibold leading-none text-white"
          aria-hidden="true"
        >
          AI
        </div>
      </div>

      <div className="hidden min-w-0 flex-1 md:block">
        <Breadcrumb />
      </div>
      <div className="flex-1 md:hidden" />

      {/* 全局数据源选择器（仅在数据源相关页面展示，避免在 QA/RAG/审计页面造成误解） */}
      {showDatasourceSelector ? (
        <div data-testid="datasource-selector-slot" className="shrink-0">
          <DataSourceSelector />
        </div>
      ) : null}

      <UserMenu />
    </header>
  )
}
