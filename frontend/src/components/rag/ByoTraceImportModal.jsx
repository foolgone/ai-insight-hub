import { useEffect, useMemo, useState } from 'react'
import { LuUpload } from 'react-icons/lu'
import { Badge } from '../Badge'
import { Button } from '../Button'
import { Input } from '../Input'
import { Modal } from '../Modal'
import { Select } from '../Select'
import { Switch } from '../Switch'
import { Textarea } from '../Textarea'
import {
  useDatasetVersionsQuery,
  useDatasetsQuery,
  useImportByoTraces,
} from '../../hooks/useRagEvaluations'
import { getErrorMessage } from '../../lib/errorMessages'
import { EVIDENCE_MATCH_MODE_OPTIONS, parseByoTracesInput } from '../../lib/ragEvaluation'

const PLACEHOLDER_JSONL = `{"item_key":"BB-1","answer":"签收后 7 天内可申请退货。","retrieved_contexts":[]}
{"query":"开票需要提供什么？","answer":"需要订单号和公司抬头税号。","retrieved_contexts":[{"content":"提供订单号和公司抬头税号即可开票","score":0.92}]}`

/**
 * BYO-Traces 离线日志导入评测弹窗：支持 JSON 数组或 JSONL 粘贴 / 上传。
 */
export function ByoTraceImportModal({ open, onClose, onImported }) {
  const [datasetId, setDatasetId] = useState('')
  const [versionId, setVersionId] = useState('')
  const [sourceLabel, setSourceLabel] = useState('')
  const [includeRetrieval, setIncludeRetrieval] = useState(false)
  const [evidenceMatchMode, setEvidenceMatchMode] = useState('exact')
  const [rawText, setRawText] = useState('')
  const [submitError, setSubmitError] = useState('')

  const datasetsQuery = useDatasetsQuery(open)
  const versionsQuery = useDatasetVersionsQuery(datasetId)
  const importMutation = useImportByoTraces()

  useEffect(() => {
    if (open) return
    setDatasetId('')
    setVersionId('')
    setSourceLabel('')
    setIncludeRetrieval(false)
    setEvidenceMatchMode('exact')
    setRawText('')
    setSubmitError('')
  }, [open])

  const datasetOptions = useMemo(
    () => (datasetsQuery.data?.items || []).map(item => ({ label: item.name, value: item.id })),
    [datasetsQuery.data]
  )

  const versionOptions = useMemo(() => {
    const rows = Array.isArray(versionsQuery.data)
      ? versionsQuery.data
      : versionsQuery.data?.items || []
    return rows
      .filter(v => v.status === 'published')
      .map(v => ({
        label: `v${v.version} · 已发布 · ${v.item_count} 条`,
        value: v.id,
      }))
  }, [versionsQuery.data])

  const parsed = useMemo(() => parseByoTracesInput(rawText), [rawText])

  const detectedModePreview = useMemo(() => {
    if (parsed.traces.length === 0) return null
    if (parsed.withContextsCount === 0) return { label: '纯黑盒模式', variant: 'warning' }
    if (parsed.withContextsCount >= parsed.traces.length) {
      return { label: '灰盒模式（全部含片段）', variant: 'success' }
    }
    return { label: '混合模式（部分含片段）', variant: 'info' }
  }, [parsed])

  const handleFileChange = async event => {
    const file = event.target.files?.[0]
    if (!file) return
    try {
      const content = await file.text()
      setRawText(content)
      setSubmitError('')
    } catch {
      setSubmitError('读取文件失败，请检查文件编码（建议 UTF-8）。')
    }
  }

  const handleSubmit = async () => {
    setSubmitError('')
    if (!versionId) {
      setSubmitError('请选择已发布的数据集版本')
      return
    }
    if (parsed.error) {
      setSubmitError(parsed.error)
      return
    }
    if (parsed.traces.length === 0) {
      setSubmitError('请粘贴或上传至少 1 条外部问答日志')
      return
    }
    try {
      const res = await importMutation.mutateAsync({
        dataset_version_id: versionId,
        traces: parsed.traces,
        include_retrieval_metrics: includeRetrieval,
        ...(includeRetrieval ? { evidence_match_mode: evidenceMatchMode } : {}),
        ...(sourceLabel.trim() ? { source_label: sourceLabel.trim() } : {}),
      })
      onImported?.(res)
      onClose?.()
    } catch (err) {
      setSubmitError(getErrorMessage(err))
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="导入外部日志评测（BYO-Traces）"
      size="lg"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={importMutation.isPending}>
            取消
          </Button>
          <Button onClick={handleSubmit} loading={importMutation.isPending}>
            导入并启动评测
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-xs leading-relaxed text-gray-600">
          当客户系统在内网隔离或不支持接口回调时，可导出问答日志在此离线阅卷；每条日志支持按{' '}
          <code className="rounded bg-gray-100 px-1 font-mono">item_key</code> 或{' '}
          <code className="rounded bg-gray-100 px-1 font-mono">query</code> 自动匹配考卷条目。
        </p>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="byo-dataset">
              考卷数据集
            </label>
            <Select
              id="byo-dataset"
              ariaLabel="选择数据集"
              options={datasetOptions}
              value={datasetId}
              placeholder="请选择数据集"
              onChange={val => {
                setDatasetId(val)
                setVersionId('')
              }}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="byo-version">
              已发布版本
            </label>
            <Select
              id="byo-version"
              ariaLabel="选择已发布版本"
              options={versionOptions}
              value={versionId}
              placeholder={datasetId ? '请选择已发布版本' : '请先选择数据集'}
              onChange={setVersionId}
            />
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="byo-source">
              日志来源标记（可选）
            </label>
            <Input
              id="byo-source"
              value={sourceLabel}
              onChange={setSourceLabel}
              placeholder="例如：prod_v2_202612"
            />
          </div>
          <div className="flex items-end pb-2">
            <Switch
              checked={includeRetrieval}
              onCheckedChange={setIncludeRetrieval}
              label="计算检索层指标（仅对含引用片段条目生效，无片段诚实跳过）"
            />
          </div>
        </div>

        {includeRetrieval ? (
          <div className="rounded-lg border border-gray-200 bg-gray-50/70 p-3">
            <label
              className="mb-1 block text-xs font-medium text-gray-700"
              htmlFor="byo-evidence-match"
            >
              证据匹配模式（灰盒检索）
            </label>
            <Select
              id="byo-evidence-match"
              ariaLabel="证据匹配模式"
              options={EVIDENCE_MATCH_MODE_OPTIONS}
              value={evidenceMatchMode}
              onChange={setEvidenceMatchMode}
            />
            <p className="mt-1 text-[11px] text-gray-500">
              外部日志片段含噪声或缺少 chunk_id 时建议选用「宽松子串匹配（substring）」
            </p>
          </div>
        ) : null}

        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="text-xs font-medium text-gray-700" htmlFor="byo-traces-input">
              日志内容（支持 JSON 数组或逐行 JSONL）
            </label>
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded border border-gray-300 bg-white px-2.5 py-1 text-xs text-gray-700 hover:bg-gray-50">
              <LuUpload className="h-3.5 w-3.5" aria-hidden="true" />
              选择 .json / .jsonl 文件
              <input
                type="file"
                accept=".json,.jsonl,.txt"
                onChange={handleFileChange}
                className="sr-only"
              />
            </label>
          </div>
          <Textarea
            id="byo-traces-input"
            rows={7}
            value={rawText}
            onChange={setRawText}
            placeholder={PLACEHOLDER_JSONL}
            className="font-mono text-xs"
          />
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {parsed.error ? (
              <span className="text-error-600">{parsed.error}</span>
            ) : parsed.traces.length > 0 ? (
              <>
                <span className="text-gray-600">
                  已解析 <strong>{parsed.traces.length}</strong> 条日志，其中{' '}
                  <strong>{parsed.withContextsCount}</strong> 条携带检索引用片段
                </span>
                {detectedModePreview ? (
                  <Badge variant={detectedModePreview.variant} size="sm">
                    {detectedModePreview.label}
                  </Badge>
                ) : null}
              </>
            ) : (
              <span className="text-gray-400">支持 JSON 数组或每行一条 JSON 对象（JSONL）</span>
            )}
          </div>
        </div>

        {submitError ? (
          <p role="alert" className="text-xs text-error-600">
            {submitError}
          </p>
        ) : null}
      </div>
    </Modal>
  )
}
