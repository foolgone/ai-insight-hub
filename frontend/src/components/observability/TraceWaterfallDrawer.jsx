import { useEffect, useMemo, useState } from 'react'
import { LuChevronDown, LuChevronRight, LuDatabase, LuLayers } from 'react-icons/lu'
import { AsyncState } from '../common/AsyncState'
import { Badge } from '../Badge'
import { Button } from '../Button'
import { Drawer } from '../Drawer'
import { useObservabilityTraceDetailQuery } from '../../hooks/useObservability'
import { usePermissions } from '../../hooks/usePermissions'
import { PromoteTraceDatasetModal } from './PromoteTraceDatasetModal'
import { formatDateTime } from '../../lib/format'
import {
  buildSpanTree,
  formatCostUsd,
  formatDurationMs,
  formatTokens,
  groupWaterfallRows,
  spanKindMeta,
  spanStatusMeta,
} from '../../lib/observability'

function prettyText(raw) {
  if (!raw) return '—'
  try {
    return JSON.stringify(JSON.parse(raw), null, 2)
  } catch {
    return raw
  }
}

/**
 * Trace Span 瀑布图与详情检查抽屉（Phase 3A）：
 * - 同一父级下 >10 条正常批处理同质子 Span 默认折叠，error/慢节点/命中 rag_trace_id 始终展开并高亮；
 * - 展示脱敏后输入输出载荷、16KB 截断与采样标记及 OTel gen_ai.* 属性。
 */
export function TraceWaterfallDrawer({ traceId, highlightRagTraceId = null, onClose }) {
  const { canWrite } = usePermissions()
  const detailQuery = useObservabilityTraceDetailQuery(traceId)
  const detail = detailQuery.data
  const [expandedGroups, setExpandedGroups] = useState(() => new Set())
  const [selectedSpanId, setSelectedSpanId] = useState('')
  const [promoteOpen, setPromoteOpen] = useState(false)

  useEffect(() => {
    setExpandedGroups(new Set())
    setSelectedSpanId('')
    setPromoteOpen(false)
  }, [traceId])

  const tree = useMemo(() => buildSpanTree(detail?.spans || []), [detail?.spans])
  const rows = useMemo(
    () =>
      groupWaterfallRows(tree, {
        expandedGroups,
        highlightRagTraceId,
      }),
    [expandedGroups, highlightRagTraceId, tree]
  )

  useEffect(() => {
    if (!detail?.spans?.length) return
    if (selectedSpanId && detail.spans.some(s => s.span_id === selectedSpanId)) return
    const target =
      (highlightRagTraceId && detail.spans.find(s => s.rag_trace_id === highlightRagTraceId)) ||
      detail.spans.find(s => s.status === 'error') ||
      detail.root_span ||
      detail.spans[0]
    if (target) setSelectedSpanId(target.span_id)
  }, [detail, highlightRagTraceId, selectedSpanId])

  const selectedSpan = useMemo(
    () => (detail?.spans || []).find(s => s.span_id === selectedSpanId) || null,
    [detail?.spans, selectedSpanId]
  )

  const canPromoteRag = useMemo(() => {
    if (!canWrite || !detail) return false
    if (selectedSpan?.rag_trace_id || selectedSpan?.span_kind === 'retrieval') return true
    return (detail.spans || []).some(
      s => Boolean(s.rag_trace_id) || s.span_kind === 'retrieval' || s.agent_name === 'rag_query'
    )
  }, [canWrite, detail, selectedSpan])

  const toggleGroup = groupKey => {
    setExpandedGroups(prev => {
      const next = new Set(prev)
      if (next.has(groupKey)) next.delete(groupKey)
      else next.add(groupKey)
      return next
    })
  }

  return (
    <Drawer
      open={Boolean(traceId)}
      onClose={onClose}
      title={detail?.root_span?.name ? `链路详情 · ${detail.root_span.name}` : '链路 Span 瀑布图'}
      size="lg"
      className="sm:max-w-5xl"
    >
      <AsyncState
        loading={detailQuery.isLoading}
        error={detailQuery.isError ? detailQuery.error : null}
        onRetry={() => detailQuery.refetch()}
      >
        {detail ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-3 rounded-md border border-gray-200 bg-gray-50 px-3.5 py-2.5 text-xs text-gray-600">
              <span className="font-mono text-gray-900">Trace {detail.trace_id}</span>
              <span>Span {detail.span_count} 条</span>
              <span className={detail.error_count > 0 ? 'font-medium text-error-700' : ''}>
                错误 {detail.error_count}
              </span>
              <span>总耗时 {formatDurationMs(detail.total_duration_ms)}</span>
              <span>Token {formatTokens(detail.input_tokens + detail.output_tokens)}</span>
              <span>成本 {formatCostUsd(detail.cost_usd)}</span>
            </div>

            <div className="grid gap-4 lg:grid-cols-12">
              <div className="space-y-1.5 rounded-md border border-gray-200 bg-white p-2.5 lg:col-span-7">
                <p className="px-1 text-[11px] font-medium uppercase tracking-wider text-gray-400">
                  调用瀑布图（Timeline）
                </p>
                <div className="max-h-[62vh] space-y-1 overflow-y-auto pr-1">
                  {rows.map(row => {
                    if (row.type === 'group') {
                      return (
                        <button
                          key={row.id}
                          type="button"
                          onClick={() => toggleGroup(row.groupKey)}
                          style={{ paddingLeft: `${row.depth * 14 + 8}px` }}
                          className="flex w-full items-center justify-between gap-2 rounded border border-dashed border-gray-200 bg-gray-50 px-2 py-1.5 text-left text-xs text-gray-600 hover:border-primary-300 hover:bg-primary-50/40"
                        >
                          <span className="flex items-center gap-1.5 truncate">
                            <LuChevronRight className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                            <LuLayers
                              className="h-3.5 w-3.5 shrink-0 text-gray-400"
                              aria-hidden="true"
                            />
                            <span className="truncate font-medium">{row.name}</span>
                            <Badge variant="default" size="sm">
                              折叠 {row.count} 条同类正常节点（点击展开）
                            </Badge>
                          </span>
                          <span className="shrink-0 font-mono text-[11px] text-gray-500">
                            累计 {formatDurationMs(row.totalDurationMs)}
                          </span>
                        </button>
                      )
                    }

                    const { span } = row
                    const kindMeta = spanKindMeta(span.span_kind)
                    const active = selectedSpanId === span.span_id
                    return (
                      <button
                        key={row.id}
                        type="button"
                        onClick={() => setSelectedSpanId(span.span_id)}
                        style={{ paddingLeft: `${row.depth * 14 + 8}px` }}
                        className={`w-full rounded border px-2 py-1.5 text-left transition-colors ${
                          active
                            ? 'border-primary-500 bg-primary-50/60'
                            : row.highlighted
                              ? 'border-warning-300 bg-warning-50/50'
                              : span.status === 'error'
                                ? 'border-error-200 bg-error-50/40'
                                : 'border-transparent hover:border-gray-200 hover:bg-gray-50'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-1.5">
                            {span.children?.length ? (
                              <LuChevronDown
                                className="h-3.5 w-3.5 shrink-0 text-gray-400"
                                aria-hidden="true"
                              />
                            ) : (
                              <span className="w-3.5 shrink-0" />
                            )}
                            <Badge variant={kindMeta.variant} size="sm">
                              {kindMeta.label}
                            </Badge>
                            <span className="truncate text-xs font-medium text-gray-900">
                              {span.name}
                            </span>
                            {span.status === 'error' ? (
                              <Badge variant="error" size="sm">
                                error
                              </Badge>
                            ) : null}
                            {row.isSlow ? (
                              <Badge variant="warning" size="sm">
                                慢节点
                              </Badge>
                            ) : null}
                            {row.highlighted ? (
                              <Badge variant="info" size="sm">
                                目标 Case
                              </Badge>
                            ) : null}
                          </div>
                          <span className="shrink-0 font-mono text-[11px] text-gray-600">
                            {formatDurationMs(span.duration_ms)}
                          </span>
                        </div>
                        <div className="relative mt-1 h-1.5 w-full overflow-hidden rounded-full bg-gray-100">
                          <div
                            className={`absolute top-0 h-full rounded-full ${
                              span.status === 'error'
                                ? 'bg-error-500'
                                : row.highlighted
                                  ? 'bg-warning-500'
                                  : 'bg-primary-500'
                            }`}
                            style={{
                              left: `${row.offsetPct}%`,
                              width: `${row.widthPct}%`,
                            }}
                          />
                        </div>
                      </button>
                    )
                  })}
                </div>
              </div>

              <div className="space-y-3 rounded-md border border-gray-200 bg-white p-3 lg:col-span-5">
                {selectedSpan ? (
                  <>
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 pb-2">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-semibold text-gray-900">
                          {selectedSpan.name}
                        </p>
                        <p className="font-mono text-[11px] text-gray-400">
                          span {selectedSpan.span_id} · {formatDateTime(selectedSpan.started_at)}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <Badge variant={spanStatusMeta(selectedSpan.status).variant} size="sm">
                          {spanStatusMeta(selectedSpan.status).label}
                        </Badge>
                        {canPromoteRag ? (
                          <Button
                            size="sm"
                            variant="outline"
                            icon={<LuDatabase className="h-3.5 w-3.5" />}
                            onClick={() => setPromoteOpen(true)}
                          >
                            加入 QA 评测集
                          </Button>
                        ) : null}
                      </div>
                    </div>

                    <dl className="grid grid-cols-2 gap-2 text-xs">
                      <div>
                        <dt className="text-gray-400">Agent / 类型</dt>
                        <dd className="font-medium text-gray-800">
                          {selectedSpan.agent_name || '—'} · {selectedSpan.span_kind}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-gray-400">模型</dt>
                        <dd className="font-mono text-gray-800">{selectedSpan.model || '—'}</dd>
                      </div>
                      <div>
                        <dt className="text-gray-400">耗时</dt>
                        <dd className="font-mono text-gray-800">
                          {formatDurationMs(selectedSpan.duration_ms)}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-gray-400">Token / 成本</dt>
                        <dd className="font-mono text-gray-800">
                          {selectedSpan.input_tokens}/{selectedSpan.output_tokens} ·{' '}
                          {formatCostUsd(selectedSpan.cost_usd)}
                        </dd>
                      </div>
                    </dl>

                    {selectedSpan.error_message || selectedSpan.error_type ? (
                      <div className="rounded border border-error-200 bg-error-50 p-2.5 text-xs text-error-700">
                        <p className="font-semibold">{selectedSpan.error_type || 'Error'}</p>
                        <p className="mt-1 whitespace-pre-wrap break-all">
                          {selectedSpan.error_message || '未知异常'}
                        </p>
                      </div>
                    ) : null}

                    <div className="flex flex-wrap gap-1.5">
                      {!selectedSpan.payload_captured ? (
                        <Badge variant="default" size="sm">
                          未留存正文载荷（批处理分级抽样）
                        </Badge>
                      ) : null}
                      {selectedSpan.payload_truncated ? (
                        <Badge variant="warning" size="sm">
                          载荷超 16KB 已截断
                        </Badge>
                      ) : null}
                    </div>

                    {selectedSpan.input_payload ? (
                      <div>
                        <p className="mb-1 text-[11px] font-medium text-gray-500">
                          输入载荷（已脱敏）
                        </p>
                        <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-all rounded bg-gray-900 p-2.5 text-[11px] text-gray-100">
                          {prettyText(selectedSpan.input_payload)}
                        </pre>
                      </div>
                    ) : null}

                    {selectedSpan.output_payload ? (
                      <div>
                        <p className="mb-1 text-[11px] font-medium text-gray-500">
                          输出载荷（已脱敏）
                        </p>
                        <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-all rounded bg-gray-900 p-2.5 text-[11px] text-gray-100">
                          {prettyText(selectedSpan.output_payload)}
                        </pre>
                      </div>
                    ) : null}

                    <div>
                      <p className="mb-1 text-[11px] font-medium text-gray-500">
                        OTel / 业务属性（attributes）
                      </p>
                      <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-all rounded border border-gray-200 bg-gray-50 p-2.5 text-[11px] text-gray-800">
                        {JSON.stringify(selectedSpan.attributes || {}, null, 2)}
                      </pre>
                    </div>
                  </>
                ) : (
                  <p className="py-8 text-center text-xs text-gray-500">
                    点击左侧 Span 节点查看属性与脱敏载荷。
                  </p>
                )}
              </div>
            </div>
          </div>
        ) : null}
      </AsyncState>
      {detail ? (
        <PromoteTraceDatasetModal
          open={promoteOpen}
          onClose={() => setPromoteOpen(false)}
          traceDetail={detail}
          selectedSpan={selectedSpan}
        />
      ) : null}
    </Drawer>
  )
}
