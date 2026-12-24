const METRICS_PREFIXES = ['/dashboard', '/quality-assessment', '/insights', '/observability']
const FORM_PREFIXES = ['/settings', '/rag-evaluations/playground']

/**
 * 根据路由路径返回对应的工作台骨架屏类型，确保切页瞬间结构大致匹配目标页面。
 * @param {string} pathname
 * @returns {'metrics' | 'form' | 'list'}
 */
export function getRouteSkeletonVariant(pathname = '') {
  if (METRICS_PREFIXES.some(prefix => pathname === prefix || pathname.startsWith(`${prefix}/`))) {
    return 'metrics'
  }
  if (FORM_PREFIXES.some(prefix => pathname === prefix || pathname.startsWith(`${prefix}/`))) {
    return 'form'
  }
  return 'list'
}
