import { useEffect, useMemo, useState } from 'react'
import { Button } from '../Button'
import { Checkbox } from '../Checkbox'
import { Input } from '../Input'
import { Modal } from '../Modal'
import { Select } from '../Select'
import { usePromoteTraceToDatasetItem } from '../../hooks/useObservability'
import {
  useDatasetVersionsQuery,
  useDatasetsQuery,
  useRagTraceQuery,
} from '../../hooks/useRagEvaluations'
import { getErrorMessage } from '../../lib/errorMessages'

const SPLIT_OPTIONS = [
  { label: '测试集（test）', value: 'test' },
  { label: '验证集（valid）', value: 'valid' },
  { label: '训练集（train）', value: 'train' },
]

function tryParseJson(raw) {
  if (!raw || typeof raw !== 'string') return {}
  try {
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

/**
 * Trace → QA 评测集一键回流弹窗（Phase 3B）：
 * - 严格映射 query / gold_answer / gold_evidence[].evidence_text；
 * - 目标版本仅允许写入草稿（或自动基于最新已发布版本复制草稿），严禁改写已发布版本快照。
 */
export function PromoteTraceDatasetModal({ open, onClose, traceDetail, selectedSpan, onPromoted }) {
  const datasetsQuery = useDatasetsQuery(open)
  const resolvedRagTraceId = useMemo(() => {
    if (selectedSpan?.rag_trace_id) return selectedSpan.rag_trace_id
    const spans = traceDetail?.spans || []
    const retrieval = spans.find(s => s.span_kind === 'retrieval' && s.rag_trace_id)
    return retrieval?.rag_trace_id || spans.find(s => s.rag_trace_id)?.rag_trace_id || ''
  }, [selectedSpan, traceDetail])

  const ragTraceQuery = useRagTraceQuery(open && resolvedRagTraceId ? resolvedRagTraceId : '')
  const promoteMutation = usePromoteTraceToDatasetItem()

  const [datasetId, setDatasetId] = useState('')
  const [versionId, setVersionId] = useState('')
  const [split, setSplit] = useState('test')
  const [category, setCategory] = useState('')
  const [queryText, setQueryText] = useState('')
  const [goldAnswer, setGoldAnswer] = useState('')
  const [selectedCtxIndexes, setSelectedCtxIndexes] = useState([])
  const [submitError, setSubmitError] = useState('')
  const [resultInfo, setResultInfo] = useState(null)

  const versionsQuery = useDatasetVersionsQuery(datasetId)

  const datasetOptions = useMemo(() => {
    const list = datasetsQuery.data?.items || []
    return list.map(ds => ({ label: ds.name, value: ds.id }))
  }, [datasetsQuery.data])

  const versions = useMemo(() => {
    const raw = versionsQuery.data
    if (Array.isArray(raw)) return raw
    return raw?.items || []
  }, [versionsQuery.data])

  const versionOptions = useMemo(
    () => [
      { label: '自动匹配草稿（无草稿则自动基于已发布版新建）', value: '' },
      ...versions.map(v => ({
        label: `v${v.version} · ${v.status === 'draft' ? '草稿（可写入）' : v.status === 'published' ? '已发布（只读）' : '已归档（只读）'}`,
        value: v.id,
        disabled: v.status !== 'draft',
      })),
    ],
    [versions]
  )

  const candidateContexts = useMemo(() => {
    const ragCtxs = ragTraceQuery.data?.retrieved_contexts
    if (Array.isArray(ragCtxs) && ragCtxs.length > 0) return ragCtxs
    const parsedOut = tryParseJson(selectedSpan?.output_payload)
    return Array.isArray(parsedOut.contexts) ? parsedOut.contexts : []
  }, [ragTraceQuery.data, selectedSpan])

  useEffect(() => {
    if (!open) {
      setSubmitError('')
      setResultInfo(null)
      return
    }
    if (!datasetId && datasetOptions.length > 0) {
      setDatasetId(datasetOptions[0].value)
    }
  }, [datasetId, datasetOptions, open])

  useEffect(() => {
    if (!open) return
    const draft = versions.find(v => v.status === 'draft')
    setVersionId(draft ? draft.id : '')
  }, [datasetId, open, versions])

  useEffect(() => {
    if (!open) return
    const parsedIn = tryParseJson(
      selectedSpan?.input_payload || traceDetail?.root_span?.input_payload
    )
    const parsedOut = tryParseJson(
      selectedSpan?.output_payload || traceDetail?.root_span?.output_payload
    )
    const initialQuery = ragTraceQuery.data?.query || parsedIn.query || ''
    const initialAnswer = ragTraceQuery.data?.answer ?? parsedOut.answer ?? ''
    setQueryText(initialQuery)
    setGoldAnswer(initialAnswer || '')
  }, [open, ragTraceQuery.data, selectedSpan, traceDetail])

  useEffect(() => {
    if (!open) return
    setSelectedCtxIndexes(candidateContexts.map((_, idx) => idx))
  }, [candidateContexts, open])

  const toggleCtx = index => {
    setSelectedCtxIndexes(prev =>
      prev.includes(index) ? prev.filter(i => i !== index) : [...prev, index]
    )
  }

  const handleSubmit = async e => {
    e.preventDefault()
    setSubmitError('')
    setResultInfo(null)
    if (!datasetId) {
      setSubmitError('请先选择目标 QA 数据集')
      return
    }
    if (!queryText.trim()) {
      setSubmitError('问题（query）不能为空')
      return
    }

    const goldEvidence = selectedCtxIndexes
      .map(idx => candidateContexts[idx])
      .filter(Boolean)
      .map(ctx => ({
        document_id: ctx.document_id || null,
        chunk_id: ctx.chunk_id || null,
        evidence_text: String(ctx.content || ctx.evidence_text || '').trim(),
        page_number: ctx.page_number || null,
        metadata: ctx.metadata || {},
      }))
      .filter(entry => entry.evidence_text.length > 0)

    try {
      const res = await promoteMutation.mutateAsync({
        traceId: traceDetail.trace_id,
        payload: {
          dataset_id: datasetId,
          version_id: versionId || null,
          auto_create_draft: true,
          rag_trace_id: resolvedRagTraceId || null,
          query: queryText.trim(),
          gold_answer: goldAnswer.trim() || null,
          gold_evidence: goldEvidence,
          category: category.trim() || null,
          split,
        },
      })
      setResultInfo(res)
      onPromoted?.(res)
    } catch (err) {
      setSubmitError(getErrorMessage(err))
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="加入 QA 评测集（Trace 回流）" size="lg">
      <form onSubmit={handleSubmit} className="space-y-4">
        <p className="rounded border border-gray-200 bg-gray-50 px-3 py-2 text-xs text-gray-600">
          将线上/任务 Trace 沉淀至 QA 数据集草稿，使用确定性幂等键{' '}
          <span className="font-mono text-gray-800">
            TRACE-{(resolvedRagTraceId || traceDetail?.trace_id || '').slice(0, 8)}...
          </span>{' '}
          防止重复录入，并严禁修改已发布版本快照。
        </p>

        {submitError ? (
          <p
            role="alert"
            className="rounded border border-error-200 bg-error-50 p-2.5 text-xs text-error-700"
          >
            {submitError}
          </p>
        ) : null}

        {resultInfo ? (
          <div
            role="status"
            className="rounded border border-success-500/30 bg-success-50 p-3 text-xs text-success-700"
          >
            {resultInfo.created
              ? `已回流写入草稿 v${resultInfo.version}（键 ${resultInfo.item_key}，版本共 ${resultInfo.item_count} 条）${
                  resultInfo.created_draft_version ? '；已自动新建草稿版本' : ''
                }。`
              : `该 Trace 已存在于目标草稿 v${resultInfo.version}（键 ${resultInfo.item_key}），已幂等跳过重复写入。`}
          </div>
        ) : null}

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700">目标数据集 *</label>
            <Select
              ariaLabel="选择目标数据集"
              options={datasetOptions}
              value={datasetId}
              placeholder={datasetsQuery.isLoading ? '加载数据集中...' : '请选择数据集'}
              onChange={val => setDatasetId(val)}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700">
              目标版本（仅草稿）
            </label>
            <Select
              ariaLabel="选择目标版本"
              options={versionOptions}
              value={versionId}
              placeholder="自动匹配草稿"
              onChange={val => setVersionId(val)}
            />
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700">
              数据集切片（split）
            </label>
            <Select
              ariaLabel="选择数据集切片"
              options={SPLIT_OPTIONS}
              value={split}
              onChange={val => setSplit(val)}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700">问题分类（可选）</label>
            <Input
              value={category}
              onChange={setCategory}
              aria-label="问题分类"
              placeholder="例如：售后退款 / 物流时效"
            />
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-gray-700">评测问题（query）*</label>
          <textarea
            rows={2}
            value={queryText}
            onChange={e => setQueryText(e.target.value)}
            className="w-full rounded border border-gray-300 px-3 py-2 text-sm text-gray-900 focus:border-primary-500 focus:outline-none"
            placeholder="从 Trace 自动提取，支持手动修订"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-gray-700">
            参考标准答案（gold_answer，可选修订）
          </label>
          <textarea
            rows={3}
            value={goldAnswer}
            onChange={e => setGoldAnswer(e.target.value)}
            className="w-full rounded border border-gray-300 px-3 py-2 text-sm text-gray-900 focus:border-primary-500 focus:outline-none"
            placeholder="建议修订为理想的标准回答"
          />
        </div>

        <div>
          <p className="mb-1.5 text-xs font-medium text-gray-700">
            参考证据上下文（勾选后映射为 gold_evidence.evidence_text，已选{' '}
            {selectedCtxIndexes.length} / {candidateContexts.length}）
          </p>
          {candidateContexts.length === 0 ? (
            <p className="rounded border border-dashed border-gray-200 px-3 py-2 text-xs text-gray-400">
              当前 Trace 暂无检索上下文片段（仍可保存问题与标准答案）。
            </p>
          ) : (
            <div className="max-h-40 space-y-2 overflow-y-auto rounded border border-gray-200 p-2.5">
              {candidateContexts.map((ctx, idx) => {
                const text = String(ctx.content || ctx.evidence_text || '').trim()
                return (
                  <div
                    key={`${ctx.chunk_id || idx}`}
                    className="flex items-start gap-2 rounded bg-gray-50 p-2 text-xs"
                  >
                    <Checkbox
                      checked={selectedCtxIndexes.includes(idx)}
                      onCheckedChange={() => toggleCtx(idx)}
                      ariaLabel={`选择上下文 ${idx + 1}`}
                    />
                    <div className="min-w-0 flex-1">
                      <p className="font-mono text-[11px] text-gray-500">
                        {ctx.title || ctx.document_id || `片段 ${idx + 1}`}
                        {ctx.score != null ? ` · score ${Number(ctx.score).toFixed(3)}` : ''}
                      </p>
                      <p className="mt-0.5 line-clamp-2 text-gray-700">{text || '—'}</p>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-gray-100 pt-3">
          <Button type="button" variant="outline" onClick={onClose}>
            {resultInfo ? '关闭' : '取消'}
          </Button>
          <Button type="submit" disabled={promoteMutation.isPending}>
            {promoteMutation.isPending ? '提交中...' : '确认加入草稿'}
          </Button>
        </div>
      </form>
    </Modal>
  )
}
