import { LuInfo, LuScale } from 'react-icons/lu'
import { AsyncState } from '../common/AsyncState'
import { Select } from '../Select'
import { Tooltip } from '../Tooltip'
import { metricMeta, rootCauseLabel } from '../../lib/ragEvaluation'

const METRIC_OPTIONS = [
  { label: '自动优先 答案正确性 (C)', value: '' },
  { label: '答案正确性 · Answer Correctness (C)', value: 'answer_correctness' },
  { label: '忠实度 · Faithfulness (F)', value: 'faithfulness' },
  { label: '答案相关性 · Answer Relevancy (R)', value: 'answer_relevancy' },
]

const DAYS_OPTIONS = [
  { label: '近 7 天', value: '7' },
  { label: '近 30 天', value: '30' },
  { label: '近 90 天', value: '90' },
]

const ROOT_CAUSE_KEYS = [
  'kb_gap',
  'retrieval_miss',
  'ranking_low',
  'hallucination',
  'judge_error',
  'other',
]

function biasDirectionText(meanBias) {
  if (typeof meanBias !== 'number') return '暂无样本'
  if (meanBias > 0.02) return '裁判偏宽'
  if (meanBias < -0.02) return '裁判偏严'
  return '基本对齐'
}

/**
 * Judge 人工校准与 Badcase 根因分布卡片（Phase 3B）。
 * 严守空态语义诚实：无确认复核或无配对评分时展示「暂无样本」，绝不伪装为 0。
 */
export function RagCalibrationCard({
  calibration,
  loading = false,
  error = null,
  onRetry,
  metricName = '',
  onChangeMetricName,
  days = 30,
  onChangeDays,
}) {
  const rootCounts = calibration?.root_cause_counts || {}
  const maxRootCount = Math.max(1, ...ROOT_CAUSE_KEYS.map(k => Number(rootCounts[k] || 0)))
  const alignment = calibration?.score_alignment || {}
  const judgeErrRate = calibration?.judge_error_rate
  const alignedMeta = alignment.aligned_metric ? metricMeta(alignment.aligned_metric) : null

  return (
    <div className="surface-card flex h-full flex-col justify-between p-5">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 pb-3">
          <div className="flex items-center gap-2">
            <LuScale className="h-4 w-4 text-primary-600" aria-hidden="true" />
            <h2 className="font-display text-base font-normal text-gray-900">
              Judge 校准与 Badcase 根因分布
            </h2>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {onChangeMetricName ? (
              <div className="w-52 min-w-[200px]">
                <Select
                  ariaLabel="校准对齐指标"
                  options={METRIC_OPTIONS}
                  value={metricName}
                  onChange={val => onChangeMetricName(val)}
                />
              </div>
            ) : null}
            {onChangeDays ? (
              <div className="w-28 min-w-[116px]">
                <Select
                  ariaLabel="校准统计窗口"
                  options={DAYS_OPTIONS}
                  value={String(days)}
                  onChange={val => onChangeDays(Number(val) || 30)}
                />
              </div>
            ) : null}
          </div>
        </div>

        <AsyncState loading={loading} error={error} onRetry={onRetry}>
          <div className="space-y-4">
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
              <div className="rounded border border-gray-100 bg-gray-50 p-2.5">
                <p className="text-[11px] text-gray-500">累计复核</p>
                <p className="mt-1 font-mono text-lg font-semibold text-gray-900">
                  {calibration?.total_reviews ?? 0}
                </p>
                <p className="text-[10px] text-gray-400">
                  已确认 {calibration?.confirmed_reviews ?? 0} 条
                </p>
              </div>
              <div className="rounded border border-gray-100 bg-gray-50 p-2.5">
                <Tooltip
                  content="已确认人工复核中归因为 judge_error 的占比，越低说明自动裁判越可靠。"
                  contentClassName="max-w-[240px] leading-relaxed"
                >
                  <p
                    tabIndex={0}
                    className="inline-flex cursor-help items-center gap-1 text-[11px] text-gray-500"
                  >
                    <span>Judge 误判率</span>
                    <LuInfo className="h-3 w-3 text-gray-400" aria-hidden="true" />
                  </p>
                </Tooltip>
                <p
                  className={
                    typeof judgeErrRate === 'number'
                      ? 'mt-1 font-mono text-lg font-semibold text-gray-900'
                      : 'mt-1 whitespace-nowrap text-base font-semibold text-gray-500'
                  }
                >
                  {typeof judgeErrRate === 'number'
                    ? `${(judgeErrRate * 100).toFixed(1)}%`
                    : '暂无样本'}
                </p>
                <p className="text-[10px] text-gray-400">归因 judge_error 占比（越低越好）</p>
              </div>
              <div className="rounded border border-gray-100 bg-gray-50 p-2.5">
                <Tooltip
                  content="裁判打分与人工打分的平均绝对误差（越接近 0 越准）；偏差均值 >0 表示裁判偏宽、<0 表示裁判偏严。"
                  contentClassName="max-w-[260px] leading-relaxed"
                >
                  <p
                    tabIndex={0}
                    className="inline-flex cursor-help items-center gap-1 text-[11px] text-gray-500"
                  >
                    <span>人工分对齐 MAE</span>
                    <LuInfo className="h-3 w-3 text-gray-400" aria-hidden="true" />
                  </p>
                </Tooltip>
                <p
                  className={
                    typeof alignment.mae === 'number'
                      ? 'mt-1 font-mono text-lg font-semibold text-gray-900'
                      : 'mt-1 whitespace-nowrap text-base font-semibold text-gray-500'
                  }
                >
                  {typeof alignment.mae === 'number' ? alignment.mae.toFixed(3) : '暂无样本'}
                </p>
                <p className="text-[10px] text-gray-400">
                  {typeof alignment.mean_bias === 'number'
                    ? `偏差 ${alignment.mean_bias >= 0 ? '+' : ''}${alignment.mean_bias.toFixed(3)} · ${biasDirectionText(alignment.mean_bias)}`
                    : '需填写 human_score'}
                </p>
              </div>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs text-gray-500">
                <span>Badcase 根因分布</span>
                <span className="font-mono text-[11px] text-gray-400">
                  配对样本 {alignment.paired_count ?? 0} 条 · 对齐{' '}
                  {alignedMeta ? `${alignedMeta.zhName} (${alignedMeta.short})` : '—'}
                </span>
              </div>
              <div className="space-y-1.5">
                {ROOT_CAUSE_KEYS.map(cause => {
                  const count = Number(rootCounts[cause] || 0)
                  const widthPct =
                    count > 0 ? Math.max(6, Math.round((count / maxRootCount) * 100)) : 0
                  return (
                    <div key={cause} className="flex items-center gap-2 text-xs">
                      <span className="w-28 shrink-0 truncate text-gray-600">
                        {rootCauseLabel(cause)}
                      </span>
                      <div className="h-2 flex-1 overflow-hidden rounded-full bg-gray-100">
                        <div
                          className={`h-full rounded-full ${
                            cause === 'judge_error' ? 'bg-warning-500' : 'bg-primary-500'
                          }`}
                          style={{ width: `${widthPct}%` }}
                        />
                      </div>
                      <span className="w-7 text-right font-mono text-gray-700">{count}</span>
                    </div>
                  )
                })}
              </div>
            </div>
          </div>
        </AsyncState>
      </div>
    </div>
  )
}
