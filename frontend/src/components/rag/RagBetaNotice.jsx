import { Badge } from '../Badge'
import { RAG_BETA_COPY } from '../../lib/ragBetaCopy'

/**
 * Judge Beta / 已知限制提示。
 * 产品口径：v1.2.5 为 frozen/inactive beta；invalid 与 known issues 只展示、不阻塞平台。
 * @param {{ issues?: Array<{key: string, label: string, count: number}>, className?: string }} props
 */
export function RagBetaNotice({ issues = [], className = '' }) {
  return (
    <div
      role="note"
      aria-label="评测 Beta 与已知限制"
      className={`rounded-md border border-warning-500/30 bg-warning-50/60 p-4 text-sm text-warning-800 ${className}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="warning" size="sm">
          Beta
        </Badge>
        <p className="font-medium">{RAG_BETA_COPY.title}</p>
      </div>
      <p className="mt-1.5 text-xs leading-relaxed text-warning-700">{RAG_BETA_COPY.description}</p>
      {issues.length ? (
        <ul className="mt-2 flex flex-wrap gap-2" aria-label="已知限制计数">
          {issues.map(issue => (
            <li key={issue.key}>
              <Badge variant="warning" size="sm">
                {issue.label} {issue.count}
              </Badge>
            </li>
          ))}
        </ul>
      ) : null}
      <details className="mt-2 text-xs text-warning-700">
        <summary className="cursor-pointer font-medium">{RAG_BETA_COPY.limitsLabel}</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5 leading-relaxed">
          {RAG_BETA_COPY.limits.map(item => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </details>
    </div>
  )
}
