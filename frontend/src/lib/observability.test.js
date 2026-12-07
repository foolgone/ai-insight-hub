import { describe, expect, it } from 'vitest'
import {
  buildSpanTree,
  formatCostUsd,
  formatDurationMs,
  formatTokens,
  groupWaterfallRows,
  spanKindMeta,
  spanStatusMeta,
} from './observability'

describe('observability helpers', () => {
  it('格式化耗时、成本、Token 与元数据徽章', () => {
    expect(formatDurationMs(450)).toBe('450 ms')
    expect(formatDurationMs(2350)).toBe('2.35 s')
    expect(formatDurationMs(65_000)).toBe('1m 5.0s')
    expect(formatDurationMs(null)).toBe('—')

    expect(formatCostUsd(0.00001)).toBe('<$0.0001')
    expect(formatCostUsd(0.123456)).toBe('$0.1235')

    expect(formatTokens(500)).toBe('500')
    expect(formatTokens(2500)).toBe('2.5k')
    expect(formatTokens(2_400_000)).toBe('2.40M')

    expect(spanStatusMeta('error')).toEqual({ label: '异常', variant: 'error' })
    expect(spanKindMeta('retrieval')).toEqual({ label: 'Retrieval', variant: 'success' })
  })

  it('构建 Span 树并折叠 >10 条同类正常子 Span，同时保留错误/慢/目标 rag_trace_id 节点展开高亮', () => {
    const baseTime = new Date('2026-12-07T10:00:00Z').getTime()
    const spans = [
      {
        span_id: 'root',
        parent_span_id: null,
        span_kind: 'workflow',
        name: 'tasks.clean_datasource',
        status: 'ok',
        duration_ms: 15000,
        started_at: new Date(baseTime).toISOString(),
        ended_at: new Date(baseTime + 15000).toISOString(),
      },
      // 12 条正常同类子 Span（应被折叠）
      ...Array.from({ length: 12 }, (_, idx) => ({
        span_id: `ok-${idx}`,
        parent_span_id: 'root',
        span_kind: 'agent',
        name: 'cleaning.invoke',
        status: 'ok',
        duration_ms: 100,
        started_at: new Date(baseTime + idx * 100).toISOString(),
        ended_at: new Date(baseTime + idx * 100 + 100).toISOString(),
      })),
      // 1 条错误同类子 Span（必须保留展开）
      {
        span_id: 'err-1',
        parent_span_id: 'root',
        span_kind: 'agent',
        name: 'cleaning.invoke',
        status: 'error',
        duration_ms: 120,
        started_at: new Date(baseTime + 1300).toISOString(),
        ended_at: new Date(baseTime + 1420).toISOString(),
      },
      // 1 条命中目标 rag_trace_id 的节点（必须保留展开并高亮）
      {
        span_id: 'rag-target',
        parent_span_id: 'root',
        span_kind: 'retrieval',
        name: 'cleaning.invoke',
        rag_trace_id: 'rag-uuid-1',
        status: 'ok',
        duration_ms: 90,
        started_at: new Date(baseTime + 1500).toISOString(),
        ended_at: new Date(baseTime + 1590).toISOString(),
      },
    ]

    const tree = buildSpanTree(spans)
    expect(tree).toHaveLength(1)
    expect(tree[0].children).toHaveLength(14)

    const collapsedRows = groupWaterfallRows(tree, { highlightRagTraceId: 'rag-uuid-1' })
    expect(collapsedRows[0]).toMatchObject({ type: 'span', id: 'root', depth: 0 })

    const groupRow = collapsedRows.find(r => r.type === 'group')
    expect(groupRow).toMatchObject({
      type: 'group',
      name: 'cleaning.invoke',
      count: 12,
      depth: 1,
    })
    expect(collapsedRows.some(r => r.id === 'err-1')).toBe(true)
    expect(collapsedRows.find(r => r.id === 'rag-target')).toMatchObject({ highlighted: true })

    // 展开该组后所有 12 条正常子 Span 均展现
    const expandedRows = groupWaterfallRows(tree, {
      expandedGroups: new Set([groupRow.groupKey]),
      highlightRagTraceId: 'rag-uuid-1',
    })
    expect(expandedRows.filter(r => r.type === 'span')).toHaveLength(15)
  })
})
