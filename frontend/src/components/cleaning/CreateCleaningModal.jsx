import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Button } from '../Button'
import { Checkbox } from '../Checkbox'
import { Modal } from '../Modal'
import { Select } from '../Select'
import { Switch } from '../Switch'
import { useDataSourcesQuery } from '../../hooks/useDataSources'
import { useDatasourceColumnsQuery, useStartCleaning } from '../../hooks/useCleaning'
import { getErrorMessage } from '../../lib/errorMessages'
import {
  CLEAN_SAMPLE_OPTIONS,
  estimateTaskRun,
  formatDurationEstimate,
} from '../../lib/taskEstimate'
import { notify } from '../../lib/toast'

const PARSE_MODE_OPTIONS = [
  { value: 'auto', label: '规则优先 + AI 兜底（推荐）' },
  { value: 'rule', label: '仅规则解析（零 Token 消耗）' },
  { value: 'llm', label: 'AI 智能抽取（适合纯文本）' },
]

const DEDUP_MODE_OPTIONS = [
  { value: 'mark', label: '仅打标签（保留记录并标记疑似重复）' },
  { value: 'drop', label: '自动剔除（直接过滤重复记录）' },
]

const FIELD_MAPPING_SLOTS = [
  { key: 'user_message', label: '用户消息列' },
  { key: 'ai_response', label: 'AI 回复列' },
  { key: 'timestamp', label: '时间列（可选）' },
  { key: 'dialogue_id', label: '会话 ID 列（可选）' },
]

const DEFAULT_PII = {
  phone: true,
  id_card: true,
  email: false,
  bank_card: true,
}

const EMPTY_MAPPING = {
  user_message: '',
  ai_response: '',
  timestamp: '',
  dialogue_id: '',
}

/**
 * 新建清洗任务（F-207）：数据源选择 + 字段映射（规则优先）+ 去重策略 + PII 脱敏。
 * @param {{ open: boolean, onClose: () => void, defaultDatasourceId?: string|null }} props
 */
export function CreateCleaningModal({ open, onClose, defaultDatasourceId = null }) {
  const { data, isLoading, isError, refetch } = useDataSourcesQuery({
    page: 1,
    limit: 100,
    sort: '-created_at',
  })
  const mutation = useStartCleaning()

  const [datasourceId, setDatasourceId] = useState('')
  const [parseMode, setParseMode] = useState('auto')
  const [fieldMapping, setFieldMapping] = useState(EMPTY_MAPPING)
  const [removeDuplicates, setRemoveDuplicates] = useState(true)
  const [dedupMode, setDedupMode] = useState('mark')
  const [normalizeText, setNormalizeText] = useState(true)
  const [piiRedaction, setPiiRedaction] = useState(DEFAULT_PII)
  const [sampleLimit, setSampleLimit] = useState('')
  const [error, setError] = useState('')

  const columnsQuery = useDatasourceColumnsQuery(datasourceId, {
    enabled: open && Boolean(datasourceId),
  })

  const datasourceOptions = useMemo(
    () => (data?.items || []).map(item => ({ label: item.name, value: item.id })),
    [data]
  )
  const selectedDatasource = useMemo(
    () => (data?.items || []).find(item => item.id === datasourceId) || null,
    [data, datasourceId]
  )
  const detectedColumns = useMemo(
    () => (Array.isArray(columnsQuery.data?.columns) ? columnsQuery.data.columns : []),
    [columnsQuery.data]
  )
  const sampleRows = useMemo(
    () => (Array.isArray(columnsQuery.data?.sample_rows) ? columnsQuery.data.sample_rows : []),
    [columnsQuery.data]
  )
  const columnOptions = useMemo(
    () => [
      { value: '', label: '自动识别 / 不映射' },
      ...detectedColumns.map(col => ({ value: col, label: col })),
    ],
    [detectedColumns]
  )

  const estimate = useMemo(
    () =>
      estimateTaskRun({
        totalRecords: selectedDatasource?.statistics?.total_records ?? 0,
        sampleLimit,
        taskType: 'clean',
      }),
    [selectedDatasource, sampleLimit]
  )
  const hasDatasourceOptions = datasourceOptions.length > 0

  useEffect(() => {
    if (!open) return
    setError('')
    const preferred = datasourceOptions.some(item => item.value === defaultDatasourceId)
      ? defaultDatasourceId
      : datasourceOptions[0]?.value || ''
    setDatasourceId(preferred)
    setParseMode('auto')
    setFieldMapping(EMPTY_MAPPING)
    setRemoveDuplicates(true)
    setDedupMode('mark')
    setNormalizeText(true)
    setPiiRedaction(DEFAULT_PII)
    setSampleLimit('')
  }, [open, defaultDatasourceId, datasourceOptions])

  useEffect(() => {
    const suggested = columnsQuery.data?.suggested_mapping
    if (!suggested || typeof suggested !== 'object') {
      setFieldMapping(EMPTY_MAPPING)
      return
    }
    setFieldMapping({
      user_message: suggested.user_message || '',
      ai_response: suggested.ai_response || '',
      timestamp: suggested.timestamp || '',
      dialogue_id: suggested.dialogue_id || '',
    })
  }, [columnsQuery.data, datasourceId])

  const handleSubmit = async () => {
    if (!datasourceId) {
      setError('请选择数据源')
      return
    }
    const activeMapping = Object.fromEntries(
      Object.entries(fieldMapping).filter(([, col]) => Boolean(col))
    )
    try {
      await mutation.mutateAsync({
        datasourceId,
        config: {
          remove_duplicates: removeDuplicates,
          dedup_mode: dedupMode,
          normalize_text: normalizeText,
          parse_mode: parseMode,
          ...(parseMode !== 'llm' && Object.keys(activeMapping).length > 0
            ? { field_mapping: activeMapping }
            : {}),
          pii_redaction: piiRedaction,
          ...(sampleLimit ? { sample_limit: Number(sampleLimit) } : {}),
        },
      })
      notify.success('清洗任务已入队')
      onClose()
    } catch (submitError) {
      if ((submitError?.status ?? submitError?.response?.status) === 428) {
        onClose()
        return
      }
      setError(getErrorMessage(submitError))
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="新建清洗任务"
      size="lg"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={mutation.isPending}>
            取消
          </Button>
          <Button
            onClick={handleSubmit}
            loading={mutation.isPending}
            disabled={mutation.isPending || isLoading || !hasDatasourceOptions}
          >
            启动清洗
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {error ? (
          <div
            role="alert"
            className="rounded border border-error-200 bg-error-50 px-3 py-2 text-sm text-error-700"
          >
            {error}
          </div>
        ) : null}

        <div>
          <span className="mb-1 block text-sm font-medium text-gray-700">数据源</span>
          {isLoading ? (
            <p className="text-sm text-gray-500">正在加载数据源...</p>
          ) : isError ? (
            <div
              role="alert"
              className="flex flex-wrap items-center justify-between gap-2 rounded border border-error-200 bg-error-50 px-3 py-2 text-sm text-error-700"
            >
              数据源加载失败
              <Button size="sm" variant="outline" onClick={() => refetch()}>
                重试
              </Button>
            </div>
          ) : !hasDatasourceOptions ? (
            <div
              role="alert"
              className="rounded border border-warning-200 bg-warning-50 px-3 py-2 text-sm text-warning-700"
            >
              <p>还没有可用数据源，先创建或选择一个数据源。</p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <Link
                  to="/data-sources?action=create"
                  onClick={onClose}
                  className="inline-flex h-8 items-center rounded border border-gray-300 bg-white px-3 text-xs text-gray-700 hover:bg-gray-50"
                >
                  新建数据源
                </Link>
                <Link
                  to="/data-sources"
                  onClick={onClose}
                  className="inline-flex h-8 items-center rounded border border-gray-300 bg-white px-3 text-xs text-gray-700 hover:bg-gray-50"
                >
                  去数据源管理
                </Link>
              </div>
            </div>
          ) : (
            <Select
              ariaLabel="选择数据源"
              options={datasourceOptions}
              value={datasourceId}
              onChange={setDatasourceId}
              placeholder="请选择数据源"
              disabled={mutation.isPending}
            />
          )}
        </div>

        <div className="space-y-3 rounded-lg border border-gray-200 p-3.5">
          <div>
            <span className="mb-1 block text-xs font-medium text-gray-700">字段解析模式</span>
            <Select
              ariaLabel="字段解析模式"
              options={PARSE_MODE_OPTIONS}
              value={parseMode}
              onChange={setParseMode}
              disabled={mutation.isPending}
            />
          </div>

          {parseMode !== 'llm' && detectedColumns.length > 0 ? (
            <div className="space-y-2.5 rounded-md border border-primary-100 bg-primary-50/40 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-medium text-gray-800">
                  结构化字段映射（已探测 {detectedColumns.length} 列）
                </span>
                {columnsQuery.data?.filename ? (
                  <span className="font-mono text-[11px] text-gray-500">
                    {columnsQuery.data.filename}
                  </span>
                ) : null}
              </div>
              <div className="grid gap-2.5 sm:grid-cols-2">
                {FIELD_MAPPING_SLOTS.map(slot => (
                  <div key={slot.key}>
                    <span className="mb-1 block text-[11px] text-gray-600">{slot.label}</span>
                    <Select
                      ariaLabel={slot.label}
                      options={columnOptions}
                      value={fieldMapping[slot.key]}
                      onChange={value =>
                        setFieldMapping(prev => ({
                          ...prev,
                          [slot.key]: value,
                        }))
                      }
                      disabled={mutation.isPending}
                    />
                  </div>
                ))}
              </div>
              {sampleRows.length > 0 ? (
                <div className="overflow-x-auto rounded border border-gray-200 bg-white">
                  <table className="min-w-full border-collapse text-[11px]">
                    <thead className="bg-gray-50 text-left text-gray-500">
                      <tr>
                        {detectedColumns.slice(0, 6).map(col => (
                          <th key={col} className="whitespace-nowrap px-2 py-1 font-medium">
                            {col}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100 text-gray-700">
                      {sampleRows.slice(0, 2).map((row, idx) => (
                        <tr key={idx}>
                          {detectedColumns.slice(0, 6).map(col => (
                            <td
                              key={col}
                              className="max-w-[160px] truncate px-2 py-1"
                              title={String(row?.[col] ?? '')}
                            >
                              {String(row?.[col] ?? '')}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
            </div>
          ) : null}

          <div className="space-y-2.5 border-t border-gray-100 pt-3">
            <Switch
              label="自动去重"
              checked={removeDuplicates}
              onCheckedChange={setRemoveDuplicates}
              disabled={mutation.isPending}
            />
            {removeDuplicates ? (
              <div>
                <span className="mb-1 block text-xs font-medium text-gray-700">去重策略</span>
                <Select
                  ariaLabel="去重策略"
                  options={DEDUP_MODE_OPTIONS}
                  value={dedupMode}
                  onChange={setDedupMode}
                  disabled={mutation.isPending}
                />
              </div>
            ) : null}
            <Switch
              label="文本标准化"
              checked={normalizeText}
              onCheckedChange={setNormalizeText}
              disabled={mutation.isPending}
            />
          </div>

          <div className="border-t border-gray-100 pt-3">
            <span className="mb-2 block text-xs font-medium text-gray-700">
              敏感信息（PII）正则脱敏
            </span>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <Checkbox
                label="手机号"
                checked={piiRedaction.phone}
                onCheckedChange={checked =>
                  setPiiRedaction(prev => ({ ...prev, phone: checked === true }))
                }
                disabled={mutation.isPending}
              />
              <Checkbox
                label="身份证号"
                checked={piiRedaction.id_card}
                onCheckedChange={checked =>
                  setPiiRedaction(prev => ({ ...prev, id_card: checked === true }))
                }
                disabled={mutation.isPending}
              />
              <Checkbox
                label="邮箱"
                checked={piiRedaction.email}
                onCheckedChange={checked =>
                  setPiiRedaction(prev => ({ ...prev, email: checked === true }))
                }
                disabled={mutation.isPending}
              />
              <Checkbox
                label="银行卡号"
                checked={piiRedaction.bank_card}
                onCheckedChange={checked =>
                  setPiiRedaction(prev => ({ ...prev, bank_card: checked === true }))
                }
                disabled={mutation.isPending}
              />
            </div>
          </div>

          <div className="border-t border-gray-100 pt-3">
            <span className="mb-1 block text-xs font-medium text-gray-700">抽样试跑范围</span>
            <Select
              ariaLabel="清洗抽样范围"
              options={CLEAN_SAMPLE_OPTIONS}
              value={sampleLimit}
              onChange={setSampleLimit}
              disabled={mutation.isPending}
            />
          </div>

          <div className="rounded bg-gray-50 px-3 py-2 text-xs text-gray-600">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>
                预计处理样本：
                <strong className="font-mono text-gray-900">{estimate.effectiveCount} 条</strong>
                {estimate.isSampled ? '（抽样试跑）' : ''}
              </span>
              <span>
                预估耗时：
                <strong className="text-gray-900">
                  {formatDurationEstimate(estimate.estimatedSeconds)}
                </strong>
              </span>
              <span>
                预估费用：
                <strong className="font-mono text-gray-900">
                  {parseMode === 'rule'
                    ? '¥0.00（规则解析）'
                    : `约 ¥${estimate.estimatedCostCny.toFixed(2)}`}
                </strong>
              </span>
            </div>
            <p className="mt-1 text-[11px] text-gray-500">
              结构化表格优先走确定性规则解析（0 Token），脱敏前后原文均会保留以便人工复核对比。
            </p>
          </div>
        </div>
      </div>
    </Modal>
  )
}
