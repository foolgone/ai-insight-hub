import { useMemo } from 'react'
import { LuTrendingUp } from 'react-icons/lu'
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { AsyncState } from '../common/AsyncState'
import { Checkbox } from '../Checkbox'
import { Select } from '../Select'
import { judgeMetricRows, shortId } from '../../lib/ragEvaluation'

const EDITORIAL_TOOLTIP = {
  background: '#FAF8F3',
  border: '1px solid #D5CFC0',
  borderRadius: 2,
  fontSize: 12,
  fontFamily: 'monospace',
  color: '#17160F',
  boxShadow: '0 8px 24px -12px rgba(23, 22, 15, 0.16)',
}

const EDITORIAL_AXIS_TICK = { fill: '#7C776A', fontSize: 10, fontFamily: 'monospace' }

function round3(value) {
  if (typeof value !== 'number' || Number.isNaN(value)) return null
  return Math.round(value * 1000) / 1000
}

/**
 * RAG 评测多轮迭代趋势图（Phase 3B 升级）：
 * - 支持后端 `/rag/evaluations/trends` 序列（默认隔离 `badcase_rerun` 子集，可开关对照）；
 * - 兼容传入 `runs` 列表做本地降级渲染。
 */
export function RagMetricsTrendCard({
  runs = [],
  trendsItems = null,
  datasetId = '',
  datasets = [],
  onSelectDataset,
  includeSubsetRuns = false,
  onToggleIncludeSubset,
  loading = false,
  error = null,
  onRetry,
}) {
  const hasServerMode = trendsItems !== null || Boolean(onSelectDataset)

  const datasetOptions = useMemo(
    () => datasets.map(ds => ({ label: ds.name, value: ds.id })),
    [datasets]
  )

  const series = useMemo(() => {
    if (Array.isArray(trendsItems)) {
      return trendsItems
        .map(point => {
          const f = round3(point.faithfulness)
          const c = round3(point.answer_correctness)
          const r = round3(point.answer_relevancy)
          const hit = round3(point.hit_rate)
          const gate = round3(point.gate_pass_rate)
          if (f === null && c === null && r === null && hit === null && gate === null) return null
          return {
            id: point.run_id,
            createdAt: point.created_at || '',
            label: `${shortId(point.run_id)}${point.selection_mode === 'badcase_rerun' ? '[子]' : ''} (${
              String(point.created_at || '').slice(5, 10) || '—'
            })`,
            faithfulness: f,
            answer_correctness: c,
            answer_relevancy: r,
            hit_rate: hit,
            gate_pass_rate: gate,
          }
        })
        .filter(Boolean)
    }

    const points = runs
      .map(run => {
        const rows = judgeMetricRows(run.aggregate)
        const byName = Object.fromEntries(rows.map(r => [r.name, r.mean]))
        const f = round3(byName.faithfulness)
        const c = round3(byName.answer_correctness)
        const r = round3(byName.answer_relevancy)
        if (f === null && c === null && r === null) return null
        return {
          id: run.id,
          createdAt: run.created_at || '',
          label: `${shortId(run.id)} (${String(run.created_at || '').slice(5, 10) || '—'})`,
          faithfulness: f,
          answer_correctness: c,
          answer_relevancy: r,
          hit_rate: null,
          gate_pass_rate: null,
        }
      })
      .filter(Boolean)

    points.sort((a, b) => String(a.createdAt).localeCompare(String(b.createdAt)))
    return points
  }, [runs, trendsItems])

  if (!hasServerMode && series.length < 2) return null

  return (
    <div className="surface-card flex h-full flex-col justify-between p-5">
      <div>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 pb-3">
          <div className="flex items-center gap-2">
            <LuTrendingUp className="h-4 w-4 text-primary-600" aria-hidden="true" />
            <h2 className="font-display text-base font-normal text-gray-900">
              {hasServerMode ? '数据集迭代趋势（主线 vs 子集隔离）' : 'F / C / R 历史指标趋势'}
            </h2>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {onSelectDataset && datasetOptions.length > 1 ? (
              <div className="w-44">
                <Select
                  ariaLabel="趋势统计数据集"
                  options={datasetOptions}
                  value={datasetId}
                  placeholder="选择数据集"
                  onChange={val => onSelectDataset(val)}
                />
              </div>
            ) : null}
            {onToggleIncludeSubset ? (
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-gray-600">
                <Checkbox
                  checked={includeSubsetRuns}
                  onCheckedChange={val => onToggleIncludeSubset(Boolean(val))}
                  ariaLabel="包含 Badcase 子集 Run"
                />
                <span>包含 Badcase 子集 Run</span>
              </label>
            ) : null}
          </div>
        </div>

        <AsyncState loading={loading} error={error} onRetry={onRetry}>
          {series.length < 2 ? (
            <div className="flex h-48 flex-col items-center justify-center rounded border border-dashed border-gray-200 bg-gray-50/70 px-4 text-center">
              <p className="text-sm font-medium text-gray-700">
                {datasetId
                  ? `当前口径下共 ${series.length} 条已聚合 Run`
                  : '请先创建并选择数据集以查看多轮趋势'}
              </p>
              <p className="mt-1 text-xs text-gray-500">
                {includeSubsetRuns
                  ? '至少需要 2 次已完成的评测 Run 才能绘制迭代折线图。'
                  : '默认已过滤 Badcase 局部子集以防曲线失真；至少需要 2 次全量 Run。'}
              </p>
            </div>
          ) : (
            <>
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-gray-500">
                <span>
                  {hasServerMode
                    ? `共 ${series.length} 次评测${
                        includeSubsetRuns ? '（含 Badcase 子集回归）' : '（仅全量主线 Run）'
                      }`
                    : `当前筛选下共 ${series.length} 次有效评测`}
                </span>
                <span className="text-gray-400">分值范围 0–1（越高越好）；虚线为检索命中率</span>
              </div>
              <div className="h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={series} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
                    <CartesianGrid stroke="#E7E2D6" strokeDasharray="2 6" vertical={false} />
                    <XAxis
                      dataKey="label"
                      tick={EDITORIAL_AXIS_TICK}
                      axisLine={{ stroke: '#E7E2D6' }}
                      tickLine={false}
                    />
                    <YAxis
                      domain={[0, 1]}
                      tick={EDITORIAL_AXIS_TICK}
                      axisLine={false}
                      tickLine={false}
                    />
                    <Tooltip
                      contentStyle={EDITORIAL_TOOLTIP}
                      formatter={(value, name) => [
                        value === null || value === undefined ? '—' : Number(value).toFixed(3),
                        name,
                      ]}
                    />
                    <Legend
                      wrapperStyle={{ fontSize: 11, fontFamily: 'monospace', color: '#7C776A' }}
                    />
                    <Line
                      type="monotone"
                      dataKey="faithfulness"
                      name="忠实度 (F)"
                      stroke="var(--chart-primary)"
                      strokeWidth={2}
                      dot={{ r: 3, fill: 'var(--chart-primary)' }}
                      connectNulls
                    />
                    <Line
                      type="monotone"
                      dataKey="answer_correctness"
                      name="正确性 (C)"
                      stroke="var(--chart-success)"
                      strokeWidth={2}
                      dot={{ r: 3, fill: 'var(--chart-success)' }}
                      connectNulls
                    />
                    <Line
                      type="monotone"
                      dataKey="answer_relevancy"
                      name="相关性 (R)"
                      stroke="var(--chart-warning)"
                      strokeWidth={2}
                      dot={{ r: 3, fill: 'var(--chart-warning)' }}
                      connectNulls
                    />
                    <Line
                      type="monotone"
                      dataKey="hit_rate"
                      name="命中率 (HIT)"
                      stroke="#475569"
                      strokeWidth={1.5}
                      strokeDasharray="4 2"
                      dot={{ r: 2 }}
                      connectNulls
                    />
                    <Line
                      type="monotone"
                      dataKey="gate_pass_rate"
                      name="门禁通过率"
                      stroke="#0f766e"
                      strokeWidth={1.5}
                      dot={{ r: 2 }}
                      connectNulls
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </>
          )}
        </AsyncState>
      </div>
    </div>
  )
}
