import clsx from 'clsx'
import { motion } from 'framer-motion'

const ACCENT_BAR = {
  primary: 'bg-primary-500',
  success: 'bg-success-500',
  warning: 'bg-warning-500',
  error: 'bg-error-500',
  info: 'bg-info-500',
}

const ICON_TONE = {
  primary: 'bg-primary-50 text-primary-600',
  success: 'bg-success-50 text-success-600',
  warning: 'bg-warning-50 text-warning-600',
  error: 'bg-error-50 text-error-600',
  info: 'bg-info-50 text-info-600',
}

/**
 * 统计卡片（shadcn/ui × 编辑部风格）：暖白卡片基座 + 顶边细色条 + 衬线等宽大数字 + 轻入场动效。
 * @param {{
 *   title: string,
 *   value: string|number,
 *   icon?: React.ReactNode,
 *   trend?: { value: number, direction: 'up'|'down' },
 *   color?: 'primary'|'success'|'warning'|'error'|'info',
 *   className?: string,
 * }} props
 */
export function StatCard({ title, value, icon, trend, color = 'primary', className }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.22, ease: 'easeOut' }}
      className={clsx(
        'surface-card group relative overflow-hidden p-5 hover:-translate-y-0.5 hover:shadow-md',
        className
      )}
    >
      <span
        className={clsx(
          'pointer-events-none absolute inset-x-0 top-0 h-[2px] opacity-80 transition-opacity group-hover:opacity-100',
          ACCENT_BAR[color] || ACCENT_BAR.primary
        )}
        aria-hidden="true"
      />
      <div className="flex items-start justify-between gap-3">
        <p className="flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.18em] text-gray-500">
          <span
            className={clsx('h-1.5 w-1.5 rounded-full', ACCENT_BAR[color] || ACCENT_BAR.primary)}
            aria-hidden="true"
          />
          {title}
        </p>
        {icon ? (
          <span
            className={clsx(
              'grid h-8 w-8 shrink-0 place-items-center rounded-md transition-transform duration-200 group-hover:scale-105',
              ICON_TONE[color] || ICON_TONE.primary
            )}
            aria-hidden="true"
          >
            {icon}
          </span>
        ) : null}
      </div>
      <p className="num mt-4 font-display text-4xl font-normal leading-none tracking-tight text-gray-900">
        {value}
      </p>
      {trend ? (
        <p
          className={clsx(
            'mt-3 font-mono text-[11px] tracking-wide',
            trend.direction === 'up' ? 'text-success-600' : 'text-error-600'
          )}
        >
          <span aria-hidden="true">{trend.direction === 'up' ? '↑' : '↓'}</span>{' '}
          {Math.abs(trend.value)}%
        </p>
      ) : null}
    </motion.div>
  )
}
