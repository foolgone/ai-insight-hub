import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Button } from '../Button'
import { Modal } from '../Modal'
import { Select } from '../Select'
import { Switch } from '../Switch'
import { useDataSourcesQuery } from '../../hooks/useDataSources'
import { useStartCleaning } from '../../hooks/useCleaning'
import { getErrorMessage } from '../../lib/errorMessages'
import {
  CLEAN_SAMPLE_OPTIONS,
  estimateTaskRun,
  formatDurationEstimate,
} from '../../lib/taskEstimate'
import { notify } from '../../lib/toast'

/**
 * 新建清洗任务（F-207）：选择数据源 + 去重/文本标准化开关（D-F09）。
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
  const [removeDuplicates, setRemoveDuplicates] = useState(true)
  const [normalizeText, setNormalizeText] = useState(true)
  const [sampleLimit, setSampleLimit] = useState('')
  const [error, setError] = useState('')

  const datasourceOptions = useMemo(
    () => (data?.items || []).map(item => ({ label: item.name, value: item.id })),
    [data]
  )
  const selectedDatasource = useMemo(
    () => (data?.items || []).find(item => item.id === datasourceId) || null,
    [data, datasourceId]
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
    setRemoveDuplicates(true)
    setNormalizeText(true)
    setSampleLimit('')
  }, [open, defaultDatasourceId, datasourceOptions])

  const handleSubmit = async () => {
    if (!datasourceId) {
      setError('请选择数据源')
      return
    }
    try {
      await mutation.mutateAsync({
        datasourceId,
        config: {
          remove_duplicates: removeDuplicates,
          normalize_text: normalizeText,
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

        <div className="space-y-3 rounded border border-gray-200 p-3">
          <Switch
            label="自动去重"
            checked={removeDuplicates}
            onCheckedChange={setRemoveDuplicates}
            disabled={mutation.isPending}
          />
          <Switch
            label="文本标准化"
            checked={normalizeText}
            onCheckedChange={setNormalizeText}
            disabled={mutation.isPending}
          />
          <div>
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
                  约 ¥{estimate.estimatedCostCny.toFixed(2)}
                </strong>
              </span>
            </div>
            <p className="mt-1 text-[11px] text-gray-500">
              敏感信息脱敏与格式标准化由固定管线执行；费用按常规对话长度估算，以实际模型账单为准。
            </p>
          </div>
        </div>
      </div>
    </Modal>
  )
}
