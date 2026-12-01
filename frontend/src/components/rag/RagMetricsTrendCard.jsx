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

/**
 * RAG 评测 F/C/R 历史趋势图（P2-3）。
 * 仅展示至少含一个已计算 Judge 指标的 Run，按时间正序排列。
 */
export function RagMetricsTrendCard({ runs = [] }) {
  const series = useMemo(() => {
    const points = runs
      .map(run => {
        const rows = judgeMetricRows(run.aggregate)
        const byName = Object.fromEntries(rows.map(r => [r.name, r.mean]))
        const f = typeof byName.faithfulness === 'number' ? Number(byName.faithfulness) : null
        const c =
          typeof byName.answer_correctness === 'number' ? Number(byName.answer_correctness) : null
        const r =
          typeof byName.answer_relevancy === 'number' ? Number(byName.answer_relevancy) : null
        if (f === null && c === null && r === null) return null
        return {
          id: run.id,
          createdAt: run.created_at || '',
          label: `${shortId(run.id)} (${String(run.created_at || '').slice(5, 10) || '—'})`,
          dataset: run.dataset_name || '—',
          faithfulness: f !== null ? Math.round(f * 1000) / 1000 : null,
          answer_correctness: c !== null ? Math.round(c * 1000) / 1000 : null,
          answer_relevancy: r !== null ? Math.round(r * 1000) / 1000 : null,
        }
      })
      .filter(Boolean)

    points.sort((a, b) => String(a.createdAt).localeCompare(String(b.createdAt)))
    return points
  }, [runs])

  if (series.length < 2) return null

  return (
    <div className="surface-card p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 pb-3">
        <div className="flex items-center gap-2">
          <LuTrendingUp className="h-4 w-4 text-primary-600" aria-hidden="true" />
          <h2 className="font-display text-base font-normal text-gray-900">
            F / C / R 历史指标趋势
          </h2>
        </div>
        <span className="font-mono text-[11px] text-gray-500">
          当前筛选下共 {series.length} 次有效评测
        </span>
      </div>
      <div className="h-60 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={series} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
            <CartesianGrid stroke="#E7E2D6" strokeDasharray="2 6" vertical={false} />
            <XAxis
              dataKey="label"
              tick={EDITORIAL_AXIS_TICK}
              axisLine={{ stroke: '#E7E2D6' }}
              tickLine={false}
            />
            <YAxis domain={[0, 1]} tick={EDITORIAL_AXIS_TICK} axisLine={false} tickLine={false} />
            <Tooltip
              contentStyle={EDITORIAL_TOOLTIP}
              formatter={(value, name) => [
                value === null || value === undefined ? '—' : Number(value).toFixed(3),
                name,
              ]}
            />
            <Legend wrapperStyle={{ fontSize: 11, fontFamily: 'monospace', color: '#7C776A' }} />
            <Line
              type="monotone"
              dataKey="faithfulness"
              name="Faithfulness (F)"
              stroke="var(--chart-primary)"
              strokeWidth={2}
              dot={{ r: 3, fill: 'var(--chart-primary)' }}
              connectNulls
            />
            <Line
              type="monotone"
              dataKey="answer_correctness"
              name="Correctness (C)"
              stroke="var(--chart-success)"
              strokeWidth={2}
              dot={{ r: 3, fill: 'var(--chart-success)' }}
              connectNulls
            />
            <Line
              type="monotone"
              dataKey="answer_relevancy"
              name="Relevancy (R)"
              stroke="var(--chart-warning)"
              strokeWidth={2}
              dot={{ r: 3, fill: 'var(--chart-warning)' }}
              connectNulls
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}
