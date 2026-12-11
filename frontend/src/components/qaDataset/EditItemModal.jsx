import { useEffect, useState } from 'react'
import { LuPlus, LuTrash2 } from 'react-icons/lu'
import { Button } from '../Button'
import { Input } from '../Input'
import { Modal } from '../Modal'
import { Select } from '../Select'
import { Textarea } from '../Textarea'
import { updateQaDatasetItem } from '../../api/qaDatasets'
import { getErrorMessage } from '../../lib/errorMessages'
import {
  EXPECTED_BEHAVIOR_OPTIONS,
  PROBE_TYPE_OPTIONS,
  SOURCE_ORIGIN_OPTIONS,
} from '../../lib/ragEvaluation'

const SPLIT_OPTIONS = [
  { label: 'test', value: 'test' },
  { label: 'valid', value: 'valid' },
  { label: 'train', value: 'train' },
]

const PROBE_SELECT_OPTIONS = [{ label: '未指定探针', value: '' }, ...PROBE_TYPE_OPTIONS]
const BEHAVIOR_SELECT_OPTIONS = [
  { label: '默认作答（answer）', value: '' },
  ...EXPECTED_BEHAVIOR_OPTIONS,
]
const ORIGIN_SELECT_OPTIONS = [{ label: '未标注来源', value: '' }, ...SOURCE_ORIGIN_OPTIONS]

function parseLineList(text) {
  return String(text || '')
    .split(/\r?\n/)
    .map(line => line.trim())
    .filter(Boolean)
}

function formatLineList(arr) {
  return Array.isArray(arr) ? arr.map(String).join('\n') : ''
}

function toEvidenceDrafts(list) {
  if (!Array.isArray(list)) return []
  return list.map(entry => ({
    evidence_text: entry?.evidence_text || '',
    document_id: entry?.document_id || '',
    chunk_id: entry?.chunk_id || '',
    page_number: entry?.page_number != null ? String(entry.page_number) : '',
    metadata: entry?.metadata && typeof entry.metadata === 'object' ? entry.metadata : {},
  }))
}

function emptyEvidenceDraft() {
  return {
    evidence_text: '',
    document_id: '',
    chunk_id: '',
    page_number: '',
    metadata: {},
  }
}

/** 编辑 draft 条目（含 gold_evidence；发布版本只读）。 */
export function EditItemModal({ open, onClose, datasetId, versionId, item, onSaved }) {
  const [query, setQuery] = useState('')
  const [goldAnswer, setGoldAnswer] = useState('')
  const [split, setSplit] = useState('test')
  const [category, setCategory] = useState('')
  const [difficulty, setDifficulty] = useState('')
  const [probeType, setProbeType] = useState('')
  const [expectedBehavior, setExpectedBehavior] = useState('')
  const [sourceOrigin, setSourceOrigin] = useState('')
  const [mustContainAll, setMustContainAll] = useState('')
  const [mustNotContain, setMustNotContain] = useState('')
  const [regexMatch, setRegexMatch] = useState('')
  const [evidences, setEvidences] = useState([])
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!open || !item) return
    setQuery(item.query || '')
    setGoldAnswer(item.gold_answer || '')
    setSplit(item.split || 'test')
    setCategory(item.category || '')
    setDifficulty(item.difficulty || '')
    const meta = item.metadata && typeof item.metadata === 'object' ? item.metadata : {}
    const assertions = meta.assertions && typeof meta.assertions === 'object' ? meta.assertions : {}
    setProbeType(meta.probe_type || '')
    setExpectedBehavior(meta.expected_behavior || '')
    setSourceOrigin(meta.source_origin || '')
    setMustContainAll(formatLineList(assertions.must_contain_all))
    setMustNotContain(formatLineList(assertions.must_not_contain))
    setRegexMatch(formatLineList(assertions.regex_match))
    setEvidences(toEvidenceDrafts(item.gold_evidence))
    setError('')
    setSubmitting(false)
  }, [open, item])

  const updateEvidenceField = (index, field, value) => {
    setEvidences(prev => prev.map((row, i) => (i === index ? { ...row, [field]: value } : row)))
  }

  const removeEvidence = index => {
    setEvidences(prev => prev.filter((_, i) => i !== index))
  }

  const addEvidence = () => {
    setEvidences(prev => [...prev, emptyEvidenceDraft()])
  }

  const handleSubmit = async () => {
    if (!query.trim()) {
      setError('query 不能为空')
      return
    }

    const normalizedEvidence = []
    for (let i = 0; i < evidences.length; i += 1) {
      const row = evidences[i]
      const text = row.evidence_text.trim()
      if (text.length < 10) {
        setError(`第 ${i + 1} 条证据正文至少需要 10 个字符`)
        return
      }
      let pageNumber = null
      const pageRaw = row.page_number.trim()
      if (pageRaw) {
        const parsed = Number(pageRaw)
        if (!Number.isInteger(parsed) || parsed < 1) {
          setError(`第 ${i + 1} 条证据页码需为大于等于 1 的整数`)
          return
        }
        pageNumber = parsed
      }
      normalizedEvidence.push({
        evidence_text: text,
        document_id: row.document_id.trim() || null,
        chunk_id: row.chunk_id.trim() || null,
        page_number: pageNumber,
        metadata: row.metadata || {},
      })
    }

    const prevMeta = item.metadata && typeof item.metadata === 'object' ? { ...item.metadata } : {}
    const existingAssertions =
      prevMeta.assertions && typeof prevMeta.assertions === 'object'
        ? { ...prevMeta.assertions }
        : {}
    const nextAll = parseLineList(mustContainAll)
    const nextNot = parseLineList(mustNotContain)
    const nextRegex = parseLineList(regexMatch)
    if (nextAll.length) existingAssertions.must_contain_all = nextAll
    else delete existingAssertions.must_contain_all
    if (nextNot.length) existingAssertions.must_not_contain = nextNot
    else delete existingAssertions.must_not_contain
    if (nextRegex.length) existingAssertions.regex_match = nextRegex
    else delete existingAssertions.regex_match

    const nextMeta = { ...prevMeta }
    if (probeType) nextMeta.probe_type = probeType
    else delete nextMeta.probe_type
    if (expectedBehavior) nextMeta.expected_behavior = expectedBehavior
    else delete nextMeta.expected_behavior
    if (sourceOrigin) nextMeta.source_origin = sourceOrigin
    else delete nextMeta.source_origin
    if (Object.keys(existingAssertions).length > 0) nextMeta.assertions = existingAssertions
    else delete nextMeta.assertions

    setError('')
    setSubmitting(true)
    try {
      const updated = await updateQaDatasetItem(datasetId, versionId, item.id, {
        query: query.trim(),
        gold_answer: goldAnswer.trim() || null,
        gold_evidence: normalizedEvidence,
        split,
        category: category.trim() || null,
        difficulty: difficulty.trim() || null,
        metadata: nextMeta,
      })
      await onSaved?.(updated)
      onClose?.()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`编辑条目 · ${item?.item_key ?? ''}`}
      size="lg"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={submitting}>
            取消
          </Button>
          <Button onClick={handleSubmit} loading={submitting}>
            保存
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="qa-edit-query">
            Query
          </label>
          <Textarea
            id="qa-edit-query"
            value={query}
            onChange={setQuery}
            rows={3}
            maxLength={10000}
          />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="qa-edit-answer">
            标准答案（可选）
          </label>
          <Textarea
            id="qa-edit-answer"
            value={goldAnswer}
            onChange={setGoldAnswer}
            rows={3}
            maxLength={20000}
          />
        </div>
        <div className="grid gap-3 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="qa-edit-split">
              Split
            </label>
            <Select
              id="qa-edit-split"
              ariaLabel="条目 split"
              options={SPLIT_OPTIONS}
              value={split}
              onChange={setSplit}
            />
          </div>
          <div>
            <label
              className="mb-1 block text-sm font-medium text-gray-700"
              htmlFor="qa-edit-category"
            >
              分类（可选）
            </label>
            <Input id="qa-edit-category" value={category} onChange={setCategory} maxLength={100} />
          </div>
          <div>
            <label
              className="mb-1 block text-sm font-medium text-gray-700"
              htmlFor="qa-edit-difficulty"
            >
              难度（可选）
            </label>
            <Input
              id="qa-edit-difficulty"
              value={difficulty}
              onChange={setDifficulty}
              maxLength={20}
              placeholder="easy / medium / hard"
            />
          </div>
        </div>

        <div className="space-y-2 border-t border-gray-200 pt-3">
          <div className="flex items-center justify-between gap-2">
            <div>
              <p className="text-sm font-medium text-gray-700">
                标准证据（gold_evidence，{evidences.length} 条）
              </p>
              <p className="text-xs text-gray-500">
                每条证据正文至少 10 字，用于复现历史检索与 Judge 评测。
              </p>
            </div>
            <Button
              size="sm"
              variant="outline"
              icon={<LuPlus className="h-3.5 w-3.5" />}
              onClick={addEvidence}
              disabled={submitting || evidences.length >= 50}
            >
              新增证据
            </Button>
          </div>

          {evidences.length === 0 ? (
            <p className="rounded border border-dashed border-gray-200 p-3 text-xs text-gray-500">
              当前无标准证据，可点击「新增证据」补充。
            </p>
          ) : (
            <div className="max-h-60 space-y-3 overflow-y-auto pr-1">
              {evidences.map((row, index) => (
                <div
                  key={index}
                  className="space-y-2 rounded border border-gray-200 bg-gray-50/60 p-3"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-medium text-gray-700">证据 #{index + 1}</span>
                    <button
                      type="button"
                      onClick={() => removeEvidence(index)}
                      disabled={submitting}
                      className="inline-flex items-center gap-1 text-xs text-error-600 hover:underline disabled:opacity-50"
                    >
                      <LuTrash2 className="h-3.5 w-3.5" />
                      删除证据 #{index + 1}
                    </button>
                  </div>
                  <div>
                    <label
                      className="mb-1 block text-xs text-gray-600"
                      htmlFor={`qa-edit-evidence-text-${index}`}
                    >
                      证据正文（必填，≥10 字）
                    </label>
                    <Textarea
                      id={`qa-edit-evidence-text-${index}`}
                      value={row.evidence_text}
                      onChange={value => updateEvidenceField(index, 'evidence_text', value)}
                      rows={2}
                      maxLength={5000}
                      placeholder="输入原文摘录（至少 10 个字符）"
                    />
                  </div>
                  <div className="grid gap-2 sm:grid-cols-3">
                    <div>
                      <label
                        className="mb-1 block text-xs text-gray-600"
                        htmlFor={`qa-edit-evidence-doc-${index}`}
                      >
                        文档 ID（可选）
                      </label>
                      <Input
                        id={`qa-edit-evidence-doc-${index}`}
                        value={row.document_id}
                        onChange={value => updateEvidenceField(index, 'document_id', value)}
                        maxLength={200}
                        placeholder="doc-refund"
                      />
                    </div>
                    <div>
                      <label
                        className="mb-1 block text-xs text-gray-600"
                        htmlFor={`qa-edit-evidence-chunk-${index}`}
                      >
                        分块 ID（可选）
                      </label>
                      <Input
                        id={`qa-edit-evidence-chunk-${index}`}
                        value={row.chunk_id}
                        onChange={value => updateEvidenceField(index, 'chunk_id', value)}
                        maxLength={200}
                        placeholder="chunk-1"
                      />
                    </div>
                    <div>
                      <label
                        className="mb-1 block text-xs text-gray-600"
                        htmlFor={`qa-edit-evidence-page-${index}`}
                      >
                        页码（可选）
                      </label>
                      <Input
                        id={`qa-edit-evidence-page-${index}`}
                        value={row.page_number}
                        onChange={value => updateEvidenceField(index, 'page_number', value)}
                        placeholder="1"
                      />
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <details className="rounded border border-gray-200 bg-gray-50/50 p-3">
          <summary className="cursor-pointer text-xs font-semibold text-gray-700">
            黑盒探针与确定性断言（可选）
          </summary>
          <div className="mt-3 space-y-3">
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <span className="mb-1 block text-xs font-medium text-gray-700">能力探针类型</span>
                <Select
                  ariaLabel="能力探针类型"
                  options={PROBE_SELECT_OPTIONS}
                  value={probeType}
                  onChange={setProbeType}
                />
              </div>
              <div>
                <span className="mb-1 block text-xs font-medium text-gray-700">
                  预期行为（拒答防线）
                </span>
                <Select
                  ariaLabel="预期行为"
                  options={BEHAVIOR_SELECT_OPTIONS}
                  value={expectedBehavior}
                  onChange={setExpectedBehavior}
                />
              </div>
              <div>
                <span className="mb-1 block text-xs font-medium text-gray-700">样本来源</span>
                <Select
                  ariaLabel="样本来源"
                  options={ORIGIN_SELECT_OPTIONS}
                  value={sourceOrigin}
                  onChange={setSourceOrigin}
                />
              </div>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-xs text-gray-600" htmlFor="qa-assert-all">
                  必含关键词（每行一条）
                </label>
                <Textarea
                  id="qa-assert-all"
                  rows={2}
                  value={mustContainAll}
                  onChange={setMustContainAll}
                  placeholder="例如：7天"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-gray-600" htmlFor="qa-assert-not">
                  违禁词红线（每行一条）
                </label>
                <Textarea
                  id="qa-assert-not"
                  rows={2}
                  value={mustNotContain}
                  onChange={setMustNotContain}
                  placeholder="例如：30天无条件"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-gray-600" htmlFor="qa-assert-regex">
                  正则匹配规则（每行一条）
                </label>
                <Textarea
                  id="qa-assert-regex"
                  rows={2}
                  value={regexMatch}
                  onChange={setRegexMatch}
                  placeholder={String.raw`\d+天`}
                />
              </div>
            </div>
          </div>
        </details>

        {error ? (
          <p role="alert" className="text-sm text-error-700">
            {error}
          </p>
        ) : null}
      </div>
    </Modal>
  )
}
