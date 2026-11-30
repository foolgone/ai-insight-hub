import { Badge } from '../Badge'
import { RAG_BETA_COPY } from '../../lib/ragBetaCopy'

/**
 * Judge β 噪声提示：固定展示；同配置比较时升级为强警告。
 * 产品口径：delta 不是因果结论，同配置/同输入也可能 ±0.2 波动。
 * @param {{ sameConfig?: boolean, className?: string }} props
 */
export function JudgeNoiseNotice({ sameConfig = false, className = '' }) {
  return (
    <div
      role="note"
      aria-label="Judge β 噪声提示"
      className={`rounded-md border border-info-500/30 bg-info-50/60 p-4 text-sm text-info-900 ${className}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="info" size="sm">
          β 噪声
        </Badge>
        <p className="font-medium">{RAG_BETA_COPY.noiseTitle}</p>
      </div>
      <p className="mt-1.5 text-xs leading-relaxed text-info-800">{RAG_BETA_COPY.noiseBody}</p>
      {sameConfig ? (
        <p
          role="alert"
          className="mt-2 rounded border border-warning-500/30 bg-warning-50 p-2 text-xs text-warning-800"
        >
          {RAG_BETA_COPY.sameConfig}
        </p>
      ) : null}
    </div>
  )
}
