import { LuAlertTriangle, LuCheckCircle2, LuInfo, LuShieldAlert } from 'react-icons/lu'
import { Badge } from '../Badge'
import { formatPercent } from '../../lib/ragEvaluation'

const BOUNDARY_STYLES = {
  blackbox: {
    wrapper: 'border-l-4 border-warning-500 border-gray-200 bg-warning-50/60',
    icon: LuAlertTriangle,
    iconClass: 'text-warning-600',
    badgeVariant: 'warning',
    badgeText: '黑盒体检模式',
  },
  graybox: {
    wrapper: 'border-l-4 border-success-500 border-gray-200 bg-success-50/50',
    icon: LuCheckCircle2,
    iconClass: 'text-success-600',
    badgeVariant: 'success',
    badgeText: '灰盒精诊模式',
  },
  partial_graybox: {
    wrapper: 'border-l-4 border-info-500 border-gray-200 bg-info-50/60',
    icon: LuInfo,
    iconClass: 'text-info-600',
    badgeVariant: 'info',
    badgeText: '混合诊断模式',
  },
  retrieval_only: {
    wrapper: 'border-l-4 border-gray-400 border-gray-200 bg-gray-50',
    icon: LuShieldAlert,
    iconClass: 'text-gray-600',
    badgeVariant: 'default',
    badgeText: '纯检索模式',
  },
}

/**
 * 结论认知边界横幅：按实际上下文可得性声明“能下什么结论、不能下什么结论”。
 * @param {{ boundary?: Object|null, className?: string }} props
 */
export function EpistemicBoundaryBanner({ boundary, className = '' }) {
  if (!boundary || !boundary.mode) return null

  const meta = BOUNDARY_STYLES[boundary.mode] || BOUNDARY_STYLES.blackbox
  const Icon = meta.icon
  const coverage =
    typeof boundary.context_coverage === 'number' ? formatPercent(boundary.context_coverage) : null

  return (
    <div
      role="region"
      aria-label="结论边界声明"
      className={`rounded-md border px-4 py-3 ${meta.wrapper} ${className}`}
    >
      <div className="flex items-start gap-3">
        <Icon className={`mt-0.5 h-5 w-5 shrink-0 ${meta.iconClass}`} aria-hidden="true" />
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={meta.badgeVariant} size="sm">
              {meta.badgeText}
            </Badge>
            <p className="text-sm font-semibold text-gray-900">{boundary.label}</p>
            {coverage !== null ? (
              <span className="font-mono text-xs text-gray-500">引用片段覆盖率 {coverage}</span>
            ) : null}
          </div>
          {boundary.statement ? (
            <p className="text-xs leading-relaxed text-gray-700">{boundary.statement}</p>
          ) : null}
        </div>
      </div>
    </div>
  )
}
