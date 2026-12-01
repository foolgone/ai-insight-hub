import { useState } from 'react'
import { LuCoins, LuCpu, LuRefreshCw } from 'react-icons/lu'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { AsyncState } from '../common/AsyncState'
import { Badge } from '../Badge'
import { Button } from '../Button'
import { Empty } from '../Empty'
import { Select } from '../Select'
import { useCostSummaryQuery } from '../../hooks/useCostSummary'

const DAY_OPTIONS = [
  { label: '最近 7 天', value: '7' },
  { label: '最近 14 天', value: '14' },
  { label: '最近 30 天', value: '30' },
]

function formatTokens(n) {
  const num = Number(n) || 0
  if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(2)}M`
  if (num >= 1_000) return `${(num / 1_000).toFixed(1)}k`
  return String(num)
}

function formatCny(v) {
  const num = Number(v) || 0
  return `¥${num.toFixed(4)}`
}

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

export function LlmCostCard() {
  const [days, setDays] = useState('7')
  const query = useCostSummaryQuery(Number(days))
  const data = query.data

  const chartData = (data?.daily || []).map(item => ({
    name: String(item.date || '').slice(5),
    cost: Number(item.total_cost || 0),
    tokens: Number(item.total_tokens || 0),
    calls: Number(item.calls || 0),
  }))

  const successRate =
    data && data.total_calls > 0
      ? `${Math.round((data.success_calls / data.total_calls) * 1000) / 10}%`
      : '—'

  return (
    <div className="surface-card p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-100 pb-3">
        <div className="flex items-center gap-2">
          <LuCoins className="h-4 w-4 text-primary-600" aria-hidden="true" />
          <h3 className="font-display text-lg font-normal text-gray-900">LLM 成本与 Token 看板</h3>
          {data?.budget_status === 'exceeded' ? (
            <Badge variant="error" size="sm">
              月预算已满
            </Badge>
          ) : data?.budget_status === 'warning' ? (
            <Badge variant="warning" size="sm">
              接近月预算
            </Badge>
          ) : null}
          {data?.pricing_version ? (
            <span className="font-mono text-[10px] text-gray-400">
              price:{data.pricing_version}
            </span>
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          <div className="w-32">
            <Select
              options={DAY_OPTIONS}
              value={days}
              onChange={value => setDays(value)}
              ariaLabel="选择统计周期"
            />
          </div>
          <Button
            size="sm"
            variant="ghost"
            aria-label="刷新成本数据"
            onClick={() => query.refetch()}
            icon={<LuRefreshCw className="h-3.5 w-3.5" />}
          />
        </div>
      </div>

      <AsyncState
        loading={query.isLoading}
        error={query.isError ? query.error : null}
        onRetry={() => query.refetch()}
      >
        {!data || data.total_calls === 0 ? (
          <div className="mt-4">
            <Empty
              title="暂无 LLM 调用记录"
              description={`最近 ${days} 天内还没有产生 LLM 调用；运行清洗、质量评估、洞察提取或 RAG 评测后将自动汇总。`}
            />
          </div>
        ) : (
          <div className="mt-4 space-y-5">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="border border-gray-100 bg-gray-50 px-3 py-2.5">
                <p className="text-[11px] text-gray-500">累计费用（{days} 天）</p>
                <p className="mt-0.5 font-mono text-base font-semibold text-gray-900">
                  {formatCny(data.total_cost)}
                </p>
                <p className="mt-0.5 text-[11px] text-gray-400">
                  今日 {formatCny(data.today_cost)}
                </p>
              </div>
              <div className="border border-gray-100 bg-gray-50 px-3 py-2.5">
                <p className="text-[11px] text-gray-500">总 Token 用量</p>
                <p className="mt-0.5 font-mono text-base font-semibold text-gray-900">
                  {formatTokens(data.total_tokens)}
                </p>
                <p className="mt-0.5 text-[11px] text-gray-400">
                  入 {formatTokens(data.input_tokens)} · 出 {formatTokens(data.output_tokens)}
                </p>
              </div>
              <div className="border border-gray-100 bg-gray-50 px-3 py-2.5">
                <p className="text-[11px] text-gray-500">调用次数 / 成功率</p>
                <p className="mt-0.5 font-mono text-base font-semibold text-gray-900">
                  {data.total_calls} · {successRate}
                </p>
                <p className="mt-0.5 text-[11px] text-gray-400">失败 {data.failed_calls} 次</p>
              </div>
              <div className="border border-gray-100 bg-gray-50 px-3 py-2.5">
                <p className="text-[11px] text-gray-500">平台 Key / BYOK</p>
                <p className="mt-0.5 font-mono text-xs font-semibold text-gray-900">
                  平台 {formatCny(data.key_source?.server_cost)}
                </p>
                <p className="mt-0.5 font-mono text-[11px] text-gray-500">
                  自带 {formatCny(data.key_source?.user_cost)}（{data.key_source?.user_calls ?? 0}
                  次）
                </p>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
              <div className="lg:col-span-2">
                <p className="mb-2 text-xs font-medium text-gray-600">每日费用趋势（CNY）</p>
                <div className="h-52 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartData} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                      <CartesianGrid stroke="#E7E2D6" strokeDasharray="2 6" vertical={false} />
                      <XAxis
                        dataKey="name"
                        tick={EDITORIAL_AXIS_TICK}
                        axisLine={{ stroke: '#E7E2D6' }}
                        tickLine={false}
                      />
                      <YAxis
                        tick={EDITORIAL_AXIS_TICK}
                        axisLine={false}
                        tickLine={false}
                        tickFormatter={v => `¥${Number(v).toFixed(2)}`}
                      />
                      <Tooltip
                        contentStyle={EDITORIAL_TOOLTIP}
                        cursor={{ fill: 'rgba(23,22,15,0.03)' }}
                        formatter={(value, name) =>
                          name === 'cost' ? [formatCny(value), '费用'] : [value, name]
                        }
                      />
                      <Bar dataKey="cost" fill="var(--chart-primary)" radius={[2, 2, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div>
                <p className="mb-2 flex items-center gap-1.5 text-xs font-medium text-gray-600">
                  <LuCpu className="h-3.5 w-3.5" aria-hidden="true" />
                  模型消耗 Top
                </p>
                <div className="divide-y divide-gray-100 border border-gray-100">
                  {(data.by_model || []).slice(0, 5).map(row => (
                    <div
                      key={`${row.service}:${row.model}`}
                      className="flex items-center justify-between gap-2 px-3 py-2 text-xs"
                    >
                      <div className="min-w-0">
                        <p className="truncate font-medium text-gray-900">{row.model}</p>
                        <p className="text-[11px] text-gray-400">
                          {row.service} · {row.calls} 次 · {formatTokens(row.total_tokens)} tok
                        </p>
                      </div>
                      <span className="shrink-0 font-mono text-gray-700">
                        {formatCny(row.total_cost)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}
      </AsyncState>
    </div>
  )
}
