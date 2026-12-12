import { LuInfo } from 'react-icons/lu'
import { Tooltip } from '../Tooltip'
import {
  DEFAULT_GATE_THRESHOLDS,
  formatScore,
  metricLayerMeta,
  metricMeta,
} from '../../lib/ragEvaluation'

/**
 * 指标悬停详情提示：展示中文名、英文名/简称、层级、一句话含义、计算口径与默认门禁阈值。
 * children 必须是单个原生 DOM 元素（或可转发 ref 的元素），以满足 Radix Tooltip Trigger asChild 约束。
 */
export function MetricTooltip({ metricName, children, side = 'top' }) {
  const meta = metricMeta(metricName)
  const layer = metricLayerMeta(meta.layer)
  const defaultThreshold = DEFAULT_GATE_THRESHOLDS[metricName]

  const content = (
    <div className="space-y-1 text-left">
      <p className="font-semibold text-white">
        {meta.zhName}
        <span className="ml-1 font-normal text-gray-300">
          （{meta.enName} · {meta.short}）
        </span>
      </p>
      <p className="text-[11px] text-primary-200">
        {layer.label} · {meta.method} · {meta.range}
      </p>
      {meta.summary ? <p className="text-[11px] text-gray-100">{meta.summary}</p> : null}
      {meta.formula ? <p className="text-[11px] text-gray-300">口径：{meta.formula}</p> : null}
      {meta.requires ? <p className="text-[11px] text-gray-300">条件：{meta.requires}</p> : null}
      {typeof defaultThreshold === 'number' ? (
        <p className="text-[11px] text-amber-300">
          默认门禁阈值：≥ {formatScore(defaultThreshold, 2)}
        </p>
      ) : null}
    </div>
  )

  return (
    <Tooltip content={content} side={side} contentClassName="max-w-[280px] leading-relaxed">
      {children}
    </Tooltip>
  )
}

/**
 * 表格列头专用的指标标注组件：展示中英文双语标签并附带悬停说明图标。
 */
export function MetricHeaderLabel({ metricName, compact = false }) {
  const meta = metricMeta(metricName)
  const label = compact ? `${meta.zhShort} (${meta.short})` : `${meta.zhName} (${meta.short})`
  return (
    <MetricTooltip metricName={metricName}>
      <span
        tabIndex={0}
        className="inline-flex cursor-help items-center gap-1 whitespace-nowrap hover:text-gray-800 focus:outline-none"
      >
        <span>{label}</span>
        <LuInfo className="h-3.5 w-3.5 shrink-0 text-gray-400" aria-hidden="true" />
      </span>
    </MetricTooltip>
  )
}
