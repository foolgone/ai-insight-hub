import { useEffect, useMemo, useRef, useState } from 'react'
import { Button } from '../Button'
import { Modal } from '../Modal'
import { Textarea } from '../Textarea'
import { importQaDatasetItems } from '../../api/qaDatasets'
import { getErrorMessage } from '../../lib/errorMessages'
import {
  CSV_TARGET_FIELDS,
  CSV_TEMPLATE,
  buildItemsFromCsv,
  inferCsvMapping,
  parseCsv,
} from '../../lib/qaDatasetCsv'

const TEMPLATE = JSON.stringify(
  [
    {
      item_key: 'Q001',
      query: '退款多久到账？',
      gold_answer: '审核通过后 3-5 个工作日原路退回。',
      gold_evidence: [
        {
          evidence_text: '退款将在审核通过后 3-5 个工作日内原路退回。',
          document_id: 'doc-refund',
          chunk_id: 'chunk-1',
          page_number: 1,
        },
      ],
      category: '售后',
      difficulty: 'easy',
      split: 'test',
    },
  ],
  null,
  2
)

/** 导入 JSON 或 CSV 条目；后端逐条校验，错误带 1-based 行号。 */
export function ImportItemsModal({ open, onClose, datasetId, version, onImported }) {
  const [mode, setMode] = useState('json')
  const [text, setText] = useState('')
  const [csvText, setCsvText] = useState('')
  const [csvMapping, setCsvMapping] = useState({})
  const [topError, setTopError] = useState('')
  const [errors, setErrors] = useState([])
  const [submitting, setSubmitting] = useState(false)
  const fileInputRef = useRef(null)

  useEffect(() => {
    if (!open) return
    setMode('json')
    setText('')
    setCsvText('')
    setCsvMapping({})
    setTopError('')
    setErrors([])
    setSubmitting(false)
  }, [open])

  const parsedCsv = useMemo(() => parseCsv(csvText), [csvText])
  const headerSignature = parsedCsv.headers.join('\u0001')

  useEffect(() => {
    if (!parsedCsv.headers.length) {
      setCsvMapping({})
      return
    }
    setCsvMapping(inferCsvMapping(parsedCsv.headers))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [headerSignature])

  const handleCsvFile = async event => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    setTopError('')
    try {
      const content = await file.text()
      setCsvText(content)
    } catch (err) {
      setTopError(`读取 CSV 文件失败：${err.message}`)
    }
  }

  const handleSubmit = async () => {
    setTopError('')
    setErrors([])
    let items

    if (mode === 'json') {
      let parsed
      try {
        parsed = JSON.parse(text || '[]')
      } catch (err) {
        setTopError(`JSON 解析失败：${err.message}`)
        return
      }
      if (!Array.isArray(parsed) || parsed.length === 0) {
        setTopError('请粘贴非空 JSON 数组')
        return
      }
      items = parsed
    } else {
      if (!parsedCsv.headers.length || parsedCsv.rows.length === 0) {
        setTopError('请粘贴或上传包含表头与数据行的 CSV')
        return
      }
      if (!csvMapping.item_key || !csvMapping.query) {
        setTopError('请先映射必填列：条目编号 (item_key) 与问题 (query)')
        return
      }
      items = buildItemsFromCsv(parsedCsv.headers, parsedCsv.rows, csvMapping)
    }

    setSubmitting(true)
    try {
      const result = await importQaDatasetItems(datasetId, version.id, items)
      await onImported?.(result)
      onClose?.()
    } catch (err) {
      setTopError(getErrorMessage(err))
      const detailErrors = err?.details?.errors
      if (Array.isArray(detailErrors)) setErrors(detailErrors)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`导入条目 · v${version?.version ?? ''}`}
      size="lg"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={submitting}>
            取消
          </Button>
          <Button onClick={handleSubmit} loading={submitting}>
            校验并导入
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex rounded border border-gray-200 p-0.5 text-xs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'json'}
              onClick={() => {
                setMode('json')
                setTopError('')
                setErrors([])
              }}
              className={`rounded px-3 py-1 font-medium transition-colors ${
                mode === 'json' ? 'bg-gray-900 text-white' : 'text-gray-600 hover:text-gray-900'
              }`}
            >
              JSON 导入
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'csv'}
              onClick={() => {
                setMode('csv')
                setTopError('')
                setErrors([])
              }}
              className={`rounded px-3 py-1 font-medium transition-colors ${
                mode === 'csv' ? 'bg-gray-900 text-white' : 'text-gray-600 hover:text-gray-900'
              }`}
            >
              CSV 导入（列映射）
            </button>
          </div>

          <div className="flex items-center gap-2">
            {mode === 'csv' ? (
              <>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".csv,text/csv"
                  onChange={handleCsvFile}
                  className="hidden"
                  aria-label="选择 CSV 文件"
                />
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={submitting}
                >
                  上传 CSV
                </Button>
              </>
            ) : null}
            <Button
              size="sm"
              variant="outline"
              onClick={() => (mode === 'json' ? setText(TEMPLATE) : setCsvText(CSV_TEMPLATE))}
              disabled={submitting}
            >
              填入模板
            </Button>
          </div>
        </div>

        {mode === 'json' ? (
          <>
            <p className="text-xs text-gray-500">
              粘贴 JSON 数组；校验失败整批不写入。每条至少包含 `item_key` 与 `query`。
            </p>
            <Textarea
              aria-label="JSON 条目"
              value={text}
              onChange={setText}
              placeholder={TEMPLATE}
              rows={12}
              className="font-mono text-xs"
              disabled={submitting}
            />
          </>
        ) : (
          <>
            <p className="text-xs text-gray-500">
              粘贴或上传 UTF-8
              CSV（首行为表头），下方自动识别列映射，可按需调整；校验失败整批不写入。
            </p>
            <Textarea
              aria-label="CSV 条目"
              value={csvText}
              onChange={setCsvText}
              placeholder={CSV_TEMPLATE}
              rows={6}
              className="font-mono text-xs"
              disabled={submitting}
            />
            {parsedCsv.headers.length > 0 ? (
              <div className="space-y-2 rounded border border-gray-200 bg-gray-50/70 p-3">
                <div className="flex items-center justify-between text-xs text-gray-600">
                  <span className="font-medium text-gray-800">字段映射</span>
                  <span>
                    识别到 {parsedCsv.headers.length} 列，共 {parsedCsv.rows.length} 条数据
                  </span>
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  {CSV_TARGET_FIELDS.map(field => (
                    <label
                      key={field.key}
                      className="flex items-center justify-between gap-2 text-xs text-gray-700"
                    >
                      <span className="shrink-0">
                        {field.label}
                        {field.required ? <span className="text-error-600"> *</span> : null}
                      </span>
                      <select
                        aria-label={`映射 ${field.key}`}
                        value={csvMapping[field.key] || ''}
                        onChange={e =>
                          setCsvMapping(prev => ({ ...prev, [field.key]: e.target.value }))
                        }
                        disabled={submitting}
                        className="w-40 rounded border border-gray-300 bg-white px-2 py-1 text-xs text-gray-900"
                      >
                        <option value="">不映射</option>
                        {parsedCsv.headers.map(header => (
                          <option key={header} value={header}>
                            {header}
                          </option>
                        ))}
                      </select>
                    </label>
                  ))}
                </div>
              </div>
            ) : null}
          </>
        )}

        {topError ? (
          <p role="alert" className="text-sm text-error-700">
            {topError}
          </p>
        ) : null}

        {errors.length ? (
          <div className="max-h-48 overflow-auto border border-error-200 bg-error-50">
            <table className="min-w-full text-xs">
              <caption className="sr-only">导入错误明细</caption>
              <thead className="border-b border-error-200 text-left text-error-700">
                <tr>
                  <th className="px-3 py-2">行号</th>
                  <th className="px-3 py-2">字段</th>
                  <th className="px-3 py-2">错误</th>
                </tr>
              </thead>
              <tbody>
                {errors.map((item, index) => (
                  <tr
                    key={`${item.index}-${item.field}-${index}`}
                    className="border-t border-error-100"
                  >
                    <td className="px-3 py-1.5 font-mono">{item.index}</td>
                    <td className="px-3 py-1.5 font-mono">{item.field}</td>
                    <td className="px-3 py-1.5">{item.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </div>
    </Modal>
  )
}
