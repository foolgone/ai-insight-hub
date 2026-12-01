import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Button } from '../Button'
import { Input } from '../Input'
import { Modal } from '../Modal'
import { Select } from '../Select'
import { generateQaDatasetDraft } from '../../api/qaDatasets'
import { useDataSourcesQuery } from '../../hooks/useDataSources'
import { getErrorMessage } from '../../lib/errorMessages'

const SOURCE_OPTIONS = [
  { label: '知识库 FAQ + 清洗对话（推荐）', value: 'both' },
  { label: '仅知识库 FAQ', value: 'knowledge' },
  { label: '仅清洗对话', value: 'dialogues' },
]

const SPLIT_OPTIONS = [
  { label: 'test', value: 'test' },
  { label: 'valid', value: 'valid' },
  { label: 'train', value: 'train' },
]

/** 从清洗对话 / 知识库 FAQ 自动生成 QA 草稿条目（不调 LLM，幂等去重）。 */
export function GenerateDraftModal({ open, onClose, datasetId, version, onGenerated }) {
  const [datasourceId, setDatasourceId] = useState('')
  const [source, setSource] = useState('both')
  const [limit, setLimit] = useState('50')
  const [minScore, setMinScore] = useState('')
  const [split, setSplit] = useState('test')
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  const dsQuery = useDataSourcesQuery({ page: 1, limit: 100 }, { enabled: open })
  const datasources = useMemo(() => dsQuery.data?.items ?? [], [dsQuery.data])
  const datasourceOptions = useMemo(
    () => datasources.map(ds => ({ label: ds.name, value: ds.id })),
    [datasources]
  )

  useEffect(() => {
    if (!open) return
    setSource('both')
    setLimit('50')
    setMinScore('')
    setSplit('test')
    setError('')
    setSubmitting(false)
  }, [open])

  useEffect(() => {
    if (!open) return
    if (!datasourceId && datasources.length > 0) {
      setDatasourceId(datasources[0].id)
    }
  }, [open, datasourceId, datasources])

  const handleSubmit = async () => {
    if (!datasourceId) {
      setError('请先选择来源数据源')
      return
    }
    const parsedLimit = Number(limit)
    if (!Number.isInteger(parsedLimit) || parsedLimit < 1 || parsedLimit > 200) {
      setError('生成条数上限需为 1–200 的整数')
      return
    }
    let parsedMinScore = null
    if (minScore.trim()) {
      const num = Number(minScore)
      if (!Number.isFinite(num) || num < 0 || num > 100) {
        setError('最低质量分需在 0–100 之间')
        return
      }
      parsedMinScore = num
    }

    setError('')
    setSubmitting(true)
    try {
      const result = await generateQaDatasetDraft(datasetId, version.id, {
        datasource_id: datasourceId,
        source,
        limit: parsedLimit,
        ...(parsedMinScore !== null ? { min_quality_score: parsedMinScore } : {}),
        split,
      })
      await onGenerated?.(result)
      onClose?.()
    } catch (err) {
      if ((err?.status ?? err?.response?.status) === 428) {
        onClose()
        return
      }
      setError(getErrorMessage(err))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`自动生成草稿 · v${version?.version ?? ''}`}
      size="md"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={submitting}>
            取消
          </Button>
          <Button onClick={handleSubmit} loading={submitting} disabled={!datasourceId}>
            生成草稿条目
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p className="text-xs text-gray-500">
          从指定数据源的活跃 FAQ 与已清洗双声道对话中自动生成草稿条目，按来源 ID
          幂等去重；生成后可在草稿中人工编辑再发布。
        </p>

        {dsQuery.isLoading ? (
          <p className="text-xs text-gray-500">正在加载数据源...</p>
        ) : datasourceOptions.length === 0 ? (
          <p className="rounded border border-dashed border-gray-200 p-3 text-xs text-gray-600">
            暂无可用数据源。请先前往{' '}
            <Link to="/data-sources" className="text-primary-600 underline">
              数据源管理
            </Link>{' '}
            上传并清洗数据。
          </p>
        ) : (
          <div>
            <label
              className="mb-1 block text-sm font-medium text-gray-700"
              htmlFor="qa-gen-datasource"
            >
              来源数据源
            </label>
            <Select
              id="qa-gen-datasource"
              ariaLabel="来源数据源"
              options={datasourceOptions}
              value={datasourceId}
              onChange={setDatasourceId}
            />
          </div>
        )}

        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="qa-gen-source">
            数据来源
          </label>
          <Select
            id="qa-gen-source"
            ariaLabel="草稿数据来源"
            options={SOURCE_OPTIONS}
            value={source}
            onChange={setSource}
          />
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="qa-gen-limit">
              最多生成条数
            </label>
            <Input id="qa-gen-limit" value={limit} onChange={setLimit} placeholder="50" />
          </div>
          <div>
            <label
              className="mb-1 block text-sm font-medium text-gray-700"
              htmlFor="qa-gen-min-score"
            >
              最低质量分（可选）
            </label>
            <Input
              id="qa-gen-min-score"
              value={minScore}
              onChange={setMinScore}
              placeholder="如 70"
            />
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="qa-gen-split">
              目标 Split
            </label>
            <Select
              id="qa-gen-split"
              ariaLabel="目标 split"
              options={SPLIT_OPTIONS}
              value={split}
              onChange={setSplit}
            />
          </div>
        </div>

        {error ? (
          <p role="alert" className="text-sm text-error-700">
            {error}
          </p>
        ) : null}
      </div>
    </Modal>
  )
}
