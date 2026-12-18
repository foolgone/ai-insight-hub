import { useState } from 'react'
import { Link } from 'react-router-dom'
import { LuChevronDown, LuChevronRight, LuExternalLink, LuFlaskConical } from 'react-icons/lu'

const METRIC_LABELS = {
  answer_correctness: '正确性 (C)',
  faithfulness: '忠实度 (F)',
  answer_relevancy: '相关性 (R)',
  context_recall: '召回 (Recall)',
  hit_rate: '命中 (Hit)',
  context_precision_at_k: 'Precision@K',
  context_precision_ap_at_k: 'Precision@AP',
}

function formatParamsSummary(params) {
  if (!params || typeof params !== 'object') return []
  return Object.entries(params)
    .filter(([, val]) => val !== null && val !== undefined && val !== '')
    .map(([key, val]) => {
      if (key === 'system_prompt') return '自定义 Prompt'
      if (key === 'temperature') return `temp=${val}`
      return `${key}=${val}`
    })
}

function formatScoreCell(score, delta) {
  if (typeof score !== 'number' || !Number.isFinite(score)) {
    return <span className="text-gray-400">-</span>
  }
  const hasDelta = typeof delta === 'number' && Number.isFinite(delta) && delta !== 0
  const deltaSign = delta > 0 ? '+' : ''
  const deltaClass = delta > 0 ? 'text-success-600' : delta < 0 ? 'text-error-600' : 'text-gray-500'
  return (
    <span className="inline-flex items-baseline gap-1 font-mono">
      <span className="text-gray-900">{score.toFixed(2)}</span>
      {hasDelta ? (
        <span className={`text-[10px] font-medium ${deltaClass}`}>
          {deltaSign}
          {delta.toFixed(2)}
        </span>
      ) : null}
    </span>
  )
}

/**
 * 对话内 Playground 多参数实测对照卡片（Phase 5C）。
 */
export function CopilotProbeCard({ report }) {
  const [answersExpanded, setAnswersExpanded] = useState(false)

  if (!report) return null

  const variants = Array.isArray(report.variants) ? report.variants : []
  const baseline = report.baseline || {}
  const baseScores = baseline.scores || {}

  const metricKeys = Array.from(
    new Set([...Object.keys(baseScores), ...variants.flatMap(v => Object.keys(v.scores || {}))])
  ).slice(0, 4)

  const boundaryLabel = report.epistemic_boundary === 'blackbox_only' ? '黑盒实测' : '灰盒实测'

  return (
    <div
      data-testid={`copilot-probe-card-${report.item_key}`}
      className="mt-2.5 rounded-lg border border-primary-200/80 bg-primary-50/20 p-3 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 font-semibold text-gray-900">
          <LuFlaskConical className="h-3.5 w-3.5 text-primary-600" aria-hidden="true" />
          <span>Playground 实测对比 · {report.item_key}</span>
        </span>
        <div className="flex items-center gap-1.5">
          <span className="rounded bg-gray-100 px-1.5 py-0.5 font-mono text-[10px] text-gray-700">
            {boundaryLabel}
          </span>
          <span className="rounded bg-primary-100/70 px-1.5 py-0.5 font-mono text-[10px] text-primary-700">
            试跑 {report.probes_used ?? variants.length}/{report.probes_budget ?? 3}
          </span>
        </div>
      </div>

      {report.query ? (
        <p className="mt-1.5 truncate text-[11px] text-gray-600">题目：{report.query}</p>
      ) : null}

      {report.boundary_note ? (
        <p className="mt-1.5 rounded bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
          {report.boundary_note}
        </p>
      ) : null}

      <div className="mt-2 overflow-x-auto rounded border border-gray-200 bg-white">
        <table className="w-full border-collapse text-left text-[11px]">
          <thead className="border-b border-gray-200 bg-gray-50 text-gray-600">
            <tr>
              <th className="px-2 py-1.5 font-medium">方案</th>
              {metricKeys.map(key => (
                <th key={key} className="px-2 py-1.5 font-medium">
                  {METRIC_LABELS[key] || key}
                </th>
              ))}
              <th className="px-2 py-1.5 font-medium">耗时</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            <tr className="bg-gray-50/50">
              <td className="px-2 py-1.5 font-medium text-gray-700">原 Run 基线</td>
              {metricKeys.map(key => (
                <td key={key} className="px-2 py-1.5">
                  {formatScoreCell(baseScores[key], 0)}
                </td>
              ))}
              <td className="px-2 py-1.5 text-gray-400">-</td>
            </tr>
            {variants.map((variant, idx) => {
              const isWinner = report.winner_label && variant.label === report.winner_label
              const paramBadges = formatParamsSummary(variant.params)
              return (
                <tr key={`${variant.label}-${idx}`} className={isWinner ? 'bg-success-50/40' : ''}>
                  <td className="px-2 py-1.5">
                    <div className="flex flex-wrap items-center gap-1">
                      <span className="font-medium text-gray-900">{variant.label}</span>
                      {isWinner ? (
                        <span className="rounded bg-success-100 px-1.5 py-0.5 text-[10px] font-medium text-success-700">
                          最优
                        </span>
                      ) : null}
                    </div>
                    {paramBadges.length > 0 ? (
                      <div className="mt-0.5 flex flex-wrap gap-1">
                        {paramBadges.map(badge => (
                          <span
                            key={badge}
                            className="rounded bg-gray-100 px-1 py-0.5 font-mono text-[10px] text-gray-600"
                          >
                            {badge}
                          </span>
                        ))}
                      </div>
                    ) : null}
                    {variant.status === 'error' && variant.error ? (
                      <p className="mt-0.5 text-[10px] text-error-600">{variant.error}</p>
                    ) : null}
                  </td>
                  {metricKeys.map(key => (
                    <td key={key} className="px-2 py-1.5">
                      {formatScoreCell(variant.scores?.[key], variant.deltas?.[key])}
                    </td>
                  ))}
                  <td className="px-2 py-1.5 font-mono text-gray-500">
                    {typeof variant.latency_ms === 'number' ? `${variant.latency_ms}ms` : '-'}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => setAnswersExpanded(v => !v)}
          className="inline-flex items-center gap-1 text-[11px] font-medium text-gray-600 hover:text-gray-900"
        >
          {answersExpanded ? (
            <LuChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <LuChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
          )}
          查看各组回答对比
        </button>

        {report.playground_url ? (
          <Link
            to={report.playground_url}
            className="inline-flex items-center gap-1 text-[11px] font-medium text-primary-700 underline hover:text-primary-800"
          >
            在 Playground 中继续调试
            <LuExternalLink className="h-3 w-3" aria-hidden="true" />
          </Link>
        ) : null}
      </div>

      {answersExpanded ? (
        <div className="mt-2 space-y-1.5 rounded border border-gray-200 bg-white p-2 text-[11px]">
          <div>
            <span className="font-medium text-gray-700">基线回答：</span>
            <span className="text-gray-600">{baseline.answer_preview || '（空）'}</span>
          </div>
          {variants.map((variant, idx) => (
            <div key={`ans-${variant.label}-${idx}`} className="border-t border-gray-100 pt-1">
              <span className="font-medium text-gray-800">{variant.label}：</span>
              <span className="text-gray-600">
                {variant.status === 'error'
                  ? variant.error || '执行失败'
                  : variant.answer_preview || '（空）'}
              </span>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  )
}
