import { Link, useLocation } from 'react-router-dom'

const ROOT_LABELS = {
  dashboard: '数据概览',
  'data-sources': '数据源管理',
  'data-cleaning': '数据清洗',
  'quality-assessment': '质量评估',
  insights: '对话洞察',
  'qa-datasets': 'QA 数据集',
  'rag-evaluations': 'RAG 评测',
  observability: '监控与链路',
  'knowledge-base': '知识库',
  reports: '报告中心',
  'audit-logs': '审计日志',
  settings: '账号与设置',
}

/**
 * 顶部面包屑：一级页面已由侧边栏高亮与页头标题表达，仅在二级/详情路由展示父级返回路径。
 */
export function Breadcrumb() {
  const { pathname } = useLocation()
  const segments = pathname.split('/').filter(Boolean)
  if (segments.length < 2) return null

  const [root, child] = segments
  const rootLabel = ROOT_LABELS[root] || root
  const childLabel =
    root === 'rag-evaluations' && child === 'playground'
      ? '单题调试'
      : root === 'rag-evaluations' && child === 'compare'
        ? 'Run 对比'
        : root === 'data-cleaning' && child === 'review'
          ? '清洗结果与人工筛选'
          : '详情'

  return (
    <nav aria-label="面包屑" className="flex min-w-0 items-center gap-2 text-xs font-medium">
      <Link
        to={`/${root}`}
        className="truncate text-gray-600 transition-colors hover:text-gray-900"
      >
        {rootLabel}
      </Link>
      <span className="text-gray-400" aria-hidden="true">
        /
      </span>
      <span className="truncate text-gray-800">{childLabel}</span>
    </nav>
  )
}
