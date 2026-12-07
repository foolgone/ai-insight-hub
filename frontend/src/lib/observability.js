/** Agent 监控与链路瀑布图纯函数工具（Phase 3A）。 */

export const AGENT_OPTIONS = [
  { label: '全部 Agent', value: '' },
  { label: '数据清洗 (cleaning)', value: 'cleaning' },
  { label: '质量评估 (evaluation)', value: 'evaluation' },
  { label: '知识提取 (extraction)', value: 'extraction' },
  { label: '对话洞察 (insight)', value: 'insight' },
  { label: '报告生成 (report)', value: 'report' },
  { label: '结构化切分 (structure)', value: 'structure' },
  { label: 'RAG Judge (rag_judge)', value: 'rag_judge' },
  { label: 'RAG 检索/问答 (rag_query)', value: 'rag_query' },
  { label: 'RAG 纯检索 (rag_retrieve)', value: 'rag_retrieve' },
  { label: 'RAG 批量评测 (rag_evaluation)', value: 'rag_evaluation' },
]

export const TIME_RANGE_OPTIONS = [
  { label: '近 24 小时', value: '24' },
  { label: '近 7 天', value: '168' },
  { label: '近 30 天', value: '720' },
]

export const LATENCY_SCOPE_OPTIONS = [
  { label: 'Agent 单次调用', value: 'agent' },
  { label: 'Root 任务/链路', value: 'root' },
  { label: 'LLM 底层节点', value: 'llm' },
]

export const TRACE_STATUS_OPTIONS = [
  { label: '全部状态', value: '' },
  { label: '仅看错误 (error)', value: 'error' },
  { label: '正常 (ok)', value: 'ok' },
  { label: '已取消 (cancelled)', value: 'cancelled' },
]

const STATUS_META = {
  ok: { label: '正常', variant: 'success' },
  error: { label: '异常', variant: 'error' },
  cancelled: { label: '已取消', variant: 'default' },
}

const KIND_META = {
  workflow: { label: 'Workflow', variant: 'info' },
  agent: { label: 'Agent', variant: 'default' },
  retrieval: { label: 'Retrieval', variant: 'success' },
  llm: { label: 'LLM', variant: 'warning' },
  tool: { label: 'Tool', variant: 'default' },
}

export function spanStatusMeta(status) {
  return STATUS_META[status] || { label: status || '未知', variant: 'default' }
}

export function spanKindMeta(kind) {
  return KIND_META[kind] || { label: kind || 'Span', variant: 'default' }
}

export function formatDurationMs(ms) {
  if (typeof ms !== 'number' || !Number.isFinite(ms)) return '—'
  if (ms < 1000) return `${Math.round(ms)} ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(2)} s`
  const mins = Math.floor(ms / 60_000)
  const secs = ((ms % 60_000) / 1000).toFixed(1)
  return `${mins}m ${secs}s`
}

export function formatCostUsd(usd) {
  if (typeof usd !== 'number' || !Number.isFinite(usd)) return '$0.0000'
  if (usd > 0 && usd < 0.0001) return '<$0.0001'
  return `$${usd.toFixed(4)}`
}

export function formatTokens(n) {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '0'
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`
  return String(Math.round(n))
}

function toMs(iso) {
  const t = iso ? new Date(iso).getTime() : NaN
  return Number.isFinite(t) ? t : 0
}

/** 将扁平 Span 数组重构为层级树（按 started_at 升序）。 */
export function buildSpanTree(spans = []) {
  if (!Array.isArray(spans) || spans.length === 0) return []
  const sorted = [...spans].sort((a, b) => toMs(a.started_at) - toMs(b.started_at))
  const byId = new Map()
  for (const span of sorted) {
    byId.set(span.span_id, { ...span, children: [] })
  }
  const roots = []
  for (const span of sorted) {
    const node = byId.get(span.span_id)
    if (span.parent_span_id && byId.has(span.parent_span_id)) {
      byId.get(span.parent_span_id).children.push(node)
    } else {
      roots.push(node)
    }
  }
  return roots
}

function hasHighlightOrIssue(node, { highlightRagTraceId, slowMs }) {
  if (node.status !== 'ok') return true
  if ((node.duration_ms || 0) >= slowMs) return true
  if (highlightRagTraceId && node.rag_trace_id === highlightRagTraceId) return true
  return (node.children || []).some(child =>
    hasHighlightOrIssue(child, { highlightRagTraceId, slowMs })
  )
}

function collectBounds(nodes, bounds = { min: Infinity, max: -Infinity }) {
  for (const node of nodes) {
    const start = toMs(node.started_at)
    const end = Math.max(start, toMs(node.ended_at), start + Number(node.duration_ms || 0))
    if (start > 0 && start < bounds.min) bounds.min = start
    if (end > bounds.max) bounds.max = end
    if (node.children?.length) collectBounds(node.children, bounds)
  }
  return bounds
}

/**
 * 将 Span 树拍平为瀑布图展示行：
 * - 同一父级下超过 10 个同类正常子 Span 默认折叠，error/慢节点/命中 rag_trace_id 始终展开并高亮。
 */
export function groupWaterfallRows(
  treeNodes = [],
  {
    expandedGroups = new Set(),
    highlightRagTraceId = null,
    slowMs = 8000,
    collapseThreshold = 10,
  } = {}
) {
  if (!treeNodes.length) return []
  const bounds = collectBounds(treeNodes)
  const minStart = Number.isFinite(bounds.min) ? bounds.min : 0
  const totalSpanMs = Math.max(bounds.max - minStart, 1)

  const rows = []

  const appendSpan = (node, depth) => {
    const start = toMs(node.started_at)
    const dur = Math.max(Number(node.duration_ms || 0), 0)
    const offsetPct = Math.max(0, Math.min(98, ((start - minStart) / totalSpanMs) * 100))
    const widthPct = Math.max(1.5, Math.min(100 - offsetPct, (dur / totalSpanMs) * 100))
    const highlighted = Boolean(highlightRagTraceId && node.rag_trace_id === highlightRagTraceId)
    rows.push({
      type: 'span',
      id: node.span_id,
      span: node,
      depth,
      offsetPct,
      widthPct,
      highlighted,
      isSlow: dur >= slowMs,
    })
    visitSiblings(node.children || [], depth + 1, node.span_id)
  }

  const visitSiblings = (siblings, depth, parentKey) => {
    if (!siblings.length) return
    // 统计同类正常节点数量
    const normalCounts = new Map()
    for (const node of siblings) {
      if (!hasHighlightOrIssue(node, { highlightRagTraceId, slowMs })) {
        normalCounts.set(node.name, (normalCounts.get(node.name) || 0) + 1)
      }
    }

    const collapsibleNames = new Set(
      [...normalCounts.entries()]
        .filter(([, count]) => count > collapseThreshold)
        .map(([name]) => name)
    )

    const emittedGroups = new Set()
    for (const node of siblings) {
      const important = hasHighlightOrIssue(node, { highlightRagTraceId, slowMs })
      if (!important && collapsibleNames.has(node.name)) {
        const groupKey = `${parentKey}:${node.name}`
        if (expandedGroups.has(groupKey)) {
          appendSpan(node, depth)
        } else if (!emittedGroups.has(groupKey)) {
          emittedGroups.add(groupKey)
          const groupChildren = siblings.filter(
            s => s.name === node.name && !hasHighlightOrIssue(s, { highlightRagTraceId, slowMs })
          )
          rows.push({
            type: 'group',
            id: `group:${groupKey}`,
            groupKey,
            name: node.name,
            count: groupChildren.length,
            depth,
            totalDurationMs: groupChildren.reduce((acc, s) => acc + Number(s.duration_ms || 0), 0),
          })
        }
      } else {
        appendSpan(node, depth)
      }
    }
  }

  visitSiblings(treeNodes, 0, 'root')
  return rows
}
