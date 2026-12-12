import { LuInfo } from 'react-icons/lu'
import { Badge } from '../Badge'
import { Tooltip } from '../Tooltip'
import {
  formatPercent,
  formatScore,
  probeTypeLabel,
  rootCauseLabel,
  symptomTagLabel,
} from '../../lib/ragEvaluation'

/**
 * 能力探针切片表现 + 拒答防线隔离与黑盒症状分布（Phase 4 2B）。
 * @param {{ aggregate?: Object|null }} props
 */
export function ProbeAndAbstentionPanel({ aggregate }) {
  const probeEntries = Object.entries(aggregate?.by_probe_type || {})
  const abstention = aggregate?.abstention || null
  const symptomEntries = Object.entries(aggregate?.symptom_distribution || {})
  const autoRootCauseEntries = Object.entries(aggregate?.auto_root_cause_distribution || {})

  const hasAbstention =
    abstention &&
    (Number(abstention.abstain_total || 0) > 0 || Number(abstention.answer_total || 0) > 0)

  if (
    probeEntries.length === 0 &&
    !hasAbstention &&
    symptomEntries.length === 0 &&
    autoRootCauseEntries.length === 0
  ) {
    return null
  }

  return (
    <div className="grid gap-4 lg:grid-cols-12">
      <div className="rounded-md border border-gray-200 bg-white p-4 lg:col-span-7">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-gray-900">
            能力探针切片表现（Probe Breakdown）
          </h2>
          <span className="text-[11px] text-gray-400">按题型定位知识库薄弱维度</span>
        </div>
        {probeEntries.length === 0 ? (
          <p className="mt-3 text-xs text-gray-500">当前考卷未标注探针分类。</p>
        ) : (
          <div className="mt-3 space-y-3">
            {probeEntries.map(([probeKey, stats]) => {
              const passRate = typeof stats.pass_rate === 'number' ? stats.pass_rate : null
              const barPct = passRate !== null ? Math.round(passRate * 100) : 0
              return (
                <div key={probeKey} className="space-y-1">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex items-center gap-2">
                      <span className="font-medium text-gray-800">{probeTypeLabel(probeKey)}</span>
                      <span className="font-mono text-[11px] text-gray-400">{stats.total} 题</span>
                    </div>
                    <div className="flex items-center gap-3 text-[11px] text-gray-600">
                      <span>通过率 {formatPercent(passRate)}</span>
                      <span>正确性(C) {formatScore(stats.correctness_mean, 2)}</span>
                      {typeof stats.assertion_pass_rate === 'number' ? (
                        <span>断言 {formatPercent(stats.assertion_pass_rate)}</span>
                      ) : null}
                    </div>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-gray-100">
                    <div
                      className="h-full rounded-full bg-primary-500 transition-all"
                      style={{ width: `${barPct}%` }}
                    />
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>

      <div className="rounded-md border border-gray-200 bg-white p-4 lg:col-span-5">
        <h2 className="text-sm font-semibold text-gray-900">拒答防线与黑盒症状初判</h2>
        {hasAbstention ? (
          <div className="mt-3 grid grid-cols-3 gap-2 text-xs">
            <div className="rounded border border-gray-100 bg-gray-50 p-2.5">
              <Tooltip
                content="应拒答题中系统诚实拒答而未编造的比例（越高越好）"
                contentClassName="max-w-[230px] leading-relaxed"
              >
                <p
                  tabIndex={0}
                  className="inline-flex cursor-help items-center gap-1 text-[11px] text-gray-500"
                >
                  <span>拒答召回率</span>
                  <LuInfo className="h-3 w-3 text-gray-400" aria-hidden="true" />
                </p>
              </Tooltip>
              <p className="mt-1 text-lg font-bold text-gray-900">
                {formatPercent(abstention.abstention_recall)}
              </p>
              <p className="text-[10px] text-gray-400">
                {abstention.abstain_correct}/{abstention.abstain_total} 题 · 越高越好
              </p>
            </div>
            <div className="rounded border border-gray-100 bg-gray-50 p-2.5">
              <Tooltip
                content="正常应答题被系统误触发拒答的比例（越低越好）"
                contentClassName="max-w-[230px] leading-relaxed"
              >
                <p
                  tabIndex={0}
                  className="inline-flex cursor-help items-center gap-1 text-[11px] text-gray-500"
                >
                  <span>正常误拒率</span>
                  <LuInfo className="h-3 w-3 text-gray-400" aria-hidden="true" />
                </p>
              </Tooltip>
              <p className="mt-1 text-lg font-bold text-gray-900">
                {formatPercent(abstention.false_abstention_rate)}
              </p>
              <p className="text-[10px] text-gray-400">
                {abstention.false_abstention_count}/{abstention.answer_total} 题 · 越低越好
              </p>
            </div>
            <div className="rounded border border-gray-100 bg-gray-50 p-2.5">
              <Tooltip
                content="剥离拒答负样本后的正常问答 Answer Correctness (C) 均值（0–1，越高越好）"
                contentClassName="max-w-[240px] leading-relaxed"
              >
                <p
                  tabIndex={0}
                  className="inline-flex cursor-help items-center gap-1 text-[11px] text-gray-500"
                >
                  <span>纯问答均分</span>
                  <LuInfo className="h-3 w-3 text-gray-400" aria-hidden="true" />
                </p>
              </Tooltip>
              <p className="mt-1 text-lg font-bold text-gray-900">
                {formatScore(abstention.normal_answer_correctness_mean, 2)}
              </p>
              <p className="text-[10px] text-gray-400">已剥离拒答题 · 越高越好</p>
            </div>
          </div>
        ) : null}

        <div className="mt-4">
          <p className="text-xs font-medium text-gray-700">自动初判症状分布（7 类黑盒表型）</p>
          {symptomEntries.length === 0 ? (
            <p className="mt-1.5 text-xs text-gray-500">暂未检出黑盒异常症状。</p>
          ) : (
            <div className="mt-2 flex flex-wrap gap-2">
              {symptomEntries.map(([tag, count]) => (
                <Badge key={tag} variant="warning" size="sm">
                  {symptomTagLabel(tag)} · {count}
                </Badge>
              ))}
            </div>
          )}
        </div>

        {autoRootCauseEntries.length > 0 ? (
          <div className="mt-4 border-t border-gray-100 pt-3">
            <p className="text-xs font-medium text-gray-700">
              灰盒根因自动定责分布（6 类根因矩阵）
            </p>
            <div className="mt-2 flex flex-wrap gap-2">
              {autoRootCauseEntries.map(([cause, count]) => (
                <Badge key={cause} variant="info" size="sm">
                  {rootCauseLabel(cause)} · {count}
                </Badge>
              ))}
            </div>
          </div>
        ) : null}
      </div>
    </div>
  )
}
