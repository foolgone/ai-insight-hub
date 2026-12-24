import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { LuActivity, LuRefreshCw, LuSearch } from 'react-icons/lu'
import { AsyncState } from '../../components/common/AsyncState'
import { PageHeader } from '../../components/common/PageHeader'
import { Badge } from '../../components/Badge'
import { Button } from '../../components/Button'
import { Empty } from '../../components/Empty'
import { Input } from '../../components/Input'
import { Pagination } from '../../components/Pagination'
import { Select } from '../../components/Select'
import { Table } from '../../components/Table'
import { TraceWaterfallDrawer } from '../../components/observability/TraceWaterfallDrawer'
import {
  useObservabilityOverviewQuery,
  useObservabilityTracesQuery,
} from '../../hooks/useObservability'
import { formatDateTime } from '../../lib/format'
import {
  AGENT_OPTIONS,
  formatCostUsd,
  formatDurationMs,
  formatTokens,
  LATENCY_SCOPE_OPTIONS,
  spanKindMeta,
  spanStatusMeta,
  TIME_RANGE_OPTIONS,
  TRACE_STATUS_OPTIONS,
} from '../../lib/observability'

const PAGE_LIMIT = 20

export default function ObservabilityPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const urlTraceId = searchParams.get('trace_id') || ''
  const urlRagTraceId = searchParams.get('rag_trace_id') || ''
  const urlTaskId = searchParams.get('task_id') || ''

  const [hours, setHours] = useState('24')
  const [agentName, setAgentName] = useState('')
  const [latencyScope, setLatencyScope] = useState('agent')
  const [statusFilter, setStatusFilter] = useState('')
  const [minDuration, setMinDuration] = useState('')
  const [searchInput, setSearchInput] = useState(urlRagTraceId || urlTaskId || '')
  const [page, setPage] = useState(1)
  const [activeTraceId, setActiveTraceId] = useState(urlTraceId)
  const autoOpenedRef = useRef('')

  const overviewQuery = useObservabilityOverviewQuery({
    hours: Number(hours) || 24,
    latency_scope: latencyScope,
    ...(agentName ? { agent_name: agentName } : {}),
  })

  const parsedMinDuration = useMemo(() => {
    const n = Number(minDuration)
    return minDuration.trim() !== '' && Number.isFinite(n) && n >= 0 ? Math.trunc(n) : undefined
  }, [minDuration])

  const tracesQuery = useObservabilityTracesQuery({
    page,
    limit: PAGE_LIMIT,
    ...(agentName ? { agent_name: agentName } : {}),
    ...(statusFilter ? { status: statusFilter } : {}),
    ...(parsedMinDuration !== undefined ? { min_duration_ms: parsedMinDuration } : {}),
    ...(urlRagTraceId ? { rag_trace_id: urlRagTraceId } : {}),
    ...(urlTaskId ? { task_id: urlTaskId } : {}),
    ...(!urlRagTraceId && !urlTaskId && searchInput.trim() ? { q: searchInput.trim() } : {}),
  })

  useEffect(() => {
    if (urlTraceId) {
      setActiveTraceId(urlTraceId)
    }
  }, [urlTraceId])

  useEffect(() => {
    const deepKey = urlRagTraceId || urlTaskId
    if (!deepKey || urlTraceId) return
    if (autoOpenedRef.current === deepKey) return
    const first = tracesQuery.data?.items?.[0]
    if (first?.trace_id) {
      autoOpenedRef.current = deepKey
      setActiveTraceId(first.trace_id)
    }
  }, [tracesQuery.data, urlRagTraceId, urlTaskId, urlTraceId])

  const overview = overviewQuery.data
  const traces = tracesQuery.data?.items || []
  const pagination = tracesQuery.data?.pagination

  const scopedCalls = overview?.scoped_calls ?? 0
  const traceCount = overview?.trace_count ?? 0
  const hasCalls = scopedCalls > 0 || traceCount > 0
  const successPct =
    scopedCalls > 0 && typeof overview?.success_rate === 'number'
      ? `${(overview.success_rate * 100).toFixed(1)}%`
      : '—'
  const errorRatePct =
    scopedCalls > 0 ? `${(((overview?.scoped_errors ?? 0) / scopedCalls) * 100).toFixed(1)}%` : '—'

  const columns = [
    {
      key: 'name',
      title: 'Trace / 入口',
      render: (_, record) => {
        const kindMeta = spanKindMeta(record.span_kind)
        return (
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge variant={kindMeta.variant} size="sm">
                {kindMeta.label}
              </Badge>
              <span className="truncate text-sm font-medium text-gray-900">{record.name}</span>
              {record.has_rag ? (
                <Badge variant="info" size="sm">
                  RAG
                </Badge>
              ) : null}
            </div>
            <p className="mt-0.5 font-mono text-[11px] text-gray-400">
              trace {record.trace_id.slice(0, 8)}
              {record.task_id ? ` · task ${record.task_id.slice(0, 8)}` : ''}
            </p>
          </div>
        )
      },
    },
    {
      key: 'agent',
      title: 'Agent / 模型',
      render: (_, record) => (
        <div className="text-xs">
          <p className="font-medium text-gray-800">{record.agent_name || '—'}</p>
          <p className="font-mono text-[11px] text-gray-400">{record.model || '—'}</p>
        </div>
      ),
    },
    {
      key: 'status',
      title: '状态',
      render: (_, record) => {
        const meta = spanStatusMeta(record.status)
        return (
          <div className="space-y-0.5">
            <Badge variant={meta.variant} size="sm">
              {meta.label}
            </Badge>
            {record.error_count > 0 ? (
              <p className="text-[11px] text-error-700">错误节点 {record.error_count}</p>
            ) : null}
          </div>
        )
      },
    },
    {
      key: 'duration',
      title: '耗时 / Span',
      render: (_, record) => (
        <div className="font-mono text-xs text-gray-800">
          <p>{formatDurationMs(record.duration_ms)}</p>
          <p className="text-[11px] text-gray-400">{record.span_count} spans</p>
        </div>
      ),
    },
    {
      key: 'cost',
      title: 'Token / 成本',
      render: (_, record) => (
        <div className="font-mono text-xs text-gray-800">
          <p>{formatTokens(record.input_tokens + record.output_tokens)}</p>
          <p className="text-[11px] text-gray-400">{formatCostUsd(record.cost_usd)}</p>
        </div>
      ),
    },
    {
      key: 'started_at',
      title: '开始时间',
      dataIndex: 'started_at',
      render: value => <span className="text-xs text-gray-500">{formatDateTime(value)}</span>,
    },
    {
      key: 'actions',
      title: '操作',
      render: (_, record) => (
        <Button size="sm" variant="outline" onClick={() => setActiveTraceId(record.trace_id)}>
          查看瀑布图
        </Button>
      ),
    },
  ]

  return (
    <section className="space-y-6">
      <PageHeader
        eyebrow="OBSERVABILITY & TRACING"
        title="Agent 监控与链路"
        description="全链路耗时瀑布图、OTel gen_ai.* 属性追踪与分级载荷回放（RAG 全量、错误/慢调用全量、批处理抽样）。"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div className="w-32">
              <Select
                options={TIME_RANGE_OPTIONS}
                value={hours}
                onChange={val => setHours(val)}
                ariaLabel="统计时间窗"
              />
            </div>
            <div className="w-40">
              <Select
                options={LATENCY_SCOPE_OPTIONS}
                value={latencyScope}
                onChange={val => setLatencyScope(val)}
                ariaLabel="延迟统计口径"
              />
            </div>
            <Button
              variant="outline"
              icon={<LuRefreshCw className="h-4 w-4" />}
              onClick={() => {
                overviewQuery.refetch()
                tracesQuery.refetch()
              }}
            >
              刷新
            </Button>
          </div>
        }
      />

      <AsyncState
        skeleton="metrics"
        loading={overviewQuery.isLoading}
        error={overviewQuery.isError ? overviewQuery.error : null}
        onRetry={() => overviewQuery.refetch()}
      >
        {!hasCalls ? (
          <div
            role="status"
            className="rounded-md border border-gray-200 bg-gray-50 px-4 py-2.5 text-xs text-gray-600"
          >
            暂无调用数据，产生 Trace 后自动汇总（当前统计窗口：近 {overview?.hours ?? hours}{' '}
            小时）。
          </div>
        ) : null}

        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-md border border-gray-200 bg-white p-4">
            <p className="text-xs font-medium text-gray-500">调用量 / 成功率</p>
            <p className="mt-2 text-2xl font-bold text-gray-900">
              {scopedCalls}{' '}
              <span
                className={
                  scopedCalls > 0
                    ? 'text-base font-medium text-success-700'
                    : 'text-base font-medium text-gray-500'
                }
              >
                ({successPct})
              </span>
            </p>
            <p className="mt-1 text-xs text-gray-500">
              共 {traceCount} 条 Trace · 失败 {overview?.scoped_errors ?? 0} 次 · 错误率{' '}
              {errorRatePct}
            </p>
          </div>
          <div className="rounded-md border border-gray-200 bg-white p-4">
            <p className="text-xs font-medium text-gray-500">P50 / P95 延迟</p>
            <p className="mt-2 text-2xl font-bold text-gray-900">
              {formatDurationMs(overview?.p50_duration_ms)}{' '}
              <span className="text-sm font-medium text-gray-500">
                / {formatDurationMs(overview?.p95_duration_ms)}
              </span>
            </p>
            <p className="mt-1 text-xs text-gray-500">
              均值 {formatDurationMs(overview?.avg_duration_ms)}
            </p>
          </div>
          <div className="rounded-md border border-gray-200 bg-white p-4">
            <p className="text-xs font-medium text-gray-500">累计 Token</p>
            <p className="mt-2 text-2xl font-bold text-gray-900">
              {formatTokens((overview?.input_tokens || 0) + (overview?.output_tokens || 0))}
            </p>
            <p className="mt-1 text-xs text-gray-500">
              输入 {formatTokens(overview?.input_tokens || 0)} · 输出{' '}
              {formatTokens(overview?.output_tokens || 0)}
            </p>
          </div>
          <div className="rounded-md border border-gray-200 bg-white p-4">
            <p className="text-xs font-medium text-gray-500">估算 LLM 成本</p>
            <p className="mt-2 text-2xl font-bold text-gray-900">
              {formatCostUsd(overview?.cost_usd || 0)}
            </p>
            <p className="mt-1 text-xs text-gray-500">统计范围：近 {overview?.hours ?? 24} 小时</p>
          </div>
        </div>

        {overview?.by_agent?.length ? (
          <div className="rounded-md border border-gray-200 bg-white p-4">
            <h2 className="text-sm font-semibold text-gray-900">各 Agent 调用与延迟分布</h2>
            <div className="mt-3 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
              {overview.by_agent.map(bucket => (
                <div
                  key={bucket.agent_name}
                  className="rounded border border-gray-100 bg-gray-50 px-3 py-2 text-xs"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-gray-900">{bucket.agent_name}</span>
                    <span className="font-mono text-gray-600">{bucket.calls} 次</span>
                  </div>
                  <p className="mt-1 text-[11px] text-gray-500">
                    P50 {formatDurationMs(bucket.p50_duration_ms)} · P95{' '}
                    {formatDurationMs(bucket.p95_duration_ms)} · 错误 {bucket.errors}
                  </p>
                </div>
              ))}
            </div>
          </div>
        ) : null}
      </AsyncState>

      <div className="space-y-3 rounded-md border border-gray-200 bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <LuActivity className="h-4 w-4 text-primary-600" aria-hidden="true" />
            <h2 className="text-base font-semibold text-gray-900">链路 Trace 列表</h2>
            {urlRagTraceId || urlTaskId ? (
              <Badge variant="info" size="sm">
                已按{' '}
                {urlRagTraceId
                  ? `RAG Trace ${urlRagTraceId.slice(0, 8)}`
                  : `Task ${urlTaskId.slice(0, 8)}`}{' '}
                过滤
              </Badge>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="w-44">
              <Select
                options={AGENT_OPTIONS}
                value={agentName}
                onChange={val => {
                  setAgentName(val)
                  setPage(1)
                }}
                ariaLabel="按 Agent 筛选 Trace"
              />
            </div>
            <div className="w-36">
              <Select
                options={TRACE_STATUS_OPTIONS}
                value={statusFilter}
                onChange={val => {
                  setStatusFilter(val)
                  setPage(1)
                }}
                ariaLabel="按状态筛选 Trace"
              />
            </div>
            <div className="w-32">
              <Input
                type="number"
                value={minDuration}
                onChange={val => {
                  setMinDuration(val)
                  setPage(1)
                }}
                placeholder="耗时 ≥ ms"
                aria-label="最小耗时毫秒"
              />
            </div>
            <div className="w-52">
              <Input
                value={searchInput}
                onChange={val => {
                  setSearchInput(val)
                  setPage(1)
                }}
                placeholder="搜索名称或 UUID..."
                prefix={<LuSearch className="h-3.5 w-3.5 text-gray-400" />}
                aria-label="搜索 Trace"
              />
            </div>
            {urlRagTraceId || urlTaskId || urlTraceId ? (
              <Button
                size="sm"
                variant="outline"
                onClick={() => {
                  setSearchParams({})
                  setSearchInput('')
                  setActiveTraceId('')
                  setPage(1)
                }}
              >
                清除定位参数
              </Button>
            ) : null}
          </div>
        </div>

        <AsyncState
          skeleton="list"
          loading={tracesQuery.isLoading}
          error={tracesQuery.isError ? tracesQuery.error : null}
          onRetry={() => tracesQuery.refetch()}
        >
          {traces.length === 0 ? (
            <Empty
              title="暂无匹配的链路 Trace"
              description="运行一次 RAG 评测、数据清洗或质量评估任务后，即可在此查看完整调用瀑布图。"
            />
          ) : (
            <>
              <Table
                columns={columns}
                dataSource={traces}
                rowKey="trace_id"
                caption="Agent 与 RAG 链路 Trace 列表"
              />
              {pagination && pagination.total > pagination.limit ? (
                <div className="flex justify-end pt-2">
                  <Pagination
                    current={pagination.page}
                    pageSize={pagination.limit}
                    total={pagination.total}
                    onChange={nextPage => setPage(nextPage)}
                  />
                </div>
              ) : null}
            </>
          )}
        </AsyncState>
      </div>

      <TraceWaterfallDrawer
        traceId={activeTraceId}
        highlightRagTraceId={urlRagTraceId || null}
        onClose={() => setActiveTraceId('')}
      />
    </section>
  )
}
