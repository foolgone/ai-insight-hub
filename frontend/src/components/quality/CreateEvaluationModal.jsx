import { useEffect, useMemo, useState } from 'react'
import { Button } from '../Button'
import { Checkbox } from '../Checkbox'
import { Input } from '../Input'
import { Modal } from '../Modal'
import { Select } from '../Select'
import { useDataSourceQuery } from '../../hooks/useDataSources'
import { useTriggerQuality } from '../../hooks/useQuality'
import { EVALUATION_DIMENSIONS as DIMENSIONS } from '../../lib/evaluation'
import { getErrorMessage } from '../../lib/errorMessages'
import {
  EVALUATION_SAMPLE_OPTIONS,
  estimateTaskRun,
  formatDurationEstimate,
} from '../../lib/taskEstimate'
import { notify } from '../../lib/toast'

/**
 * 新建评估任务（F-306）：请求体 `{data_ids, config:{dimensions, threshold, sample_limit?}}`（A-9，无 include_kb）。
 * @param {{ open: boolean, onClose: () => void, datasourceId?: string|null }} props
 */
export function CreateEvaluationModal({ open, onClose, datasourceId = null }) {
  const mutation = useTriggerQuality()
  const datasourceQuery = useDataSourceQuery(open ? datasourceId : null)
  const [dimensions, setDimensions] = useState(DIMENSIONS.map(item => item.key))
  const [threshold, setThreshold] = useState('70')
  const [sampleLimit, setSampleLimit] = useState('')
  const [error, setError] = useState('')

  const estimate = useMemo(() => {
    const stats = datasourceQuery.data?.statistics
    const total = stats?.cleaned_records ?? stats?.total_records ?? 0
    return estimateTaskRun({
      totalRecords: total,
      sampleLimit,
      taskType: 'evaluate',
    })
  }, [datasourceQuery.data, sampleLimit])

  useEffect(() => {
    if (!open) return
    setDimensions(DIMENSIONS.map(item => item.key))
    setThreshold('70')
    setSampleLimit('')
    setError('')
  }, [open])

  const toggleDimension = (key, checked) => {
    setDimensions(current =>
      checked ? [...new Set([...current, key])] : current.filter(item => item !== key)
    )
  }

  const handleSubmit = async () => {
    if (!datasourceId) {
      setError('请先选择数据源')
      return
    }
    if (dimensions.length === 0) {
      setError('至少选择一个评估维度')
      return
    }
    try {
      await mutation.mutateAsync({
        datasourceId,
        dimensions,
        threshold: Number(threshold) || 70,
        ...(sampleLimit ? { sampleLimit: Number(sampleLimit) } : {}),
      })
      notify.success('评估任务已入队')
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
      title="新建评估任务"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={mutation.isPending}>
            取消
          </Button>
          <Button onClick={handleSubmit} loading={mutation.isPending} disabled={mutation.isPending}>
            启动评估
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

        <div className="space-y-2">
          <span className="block text-sm font-medium text-gray-700">评估维度</span>
          {DIMENSIONS.map(item => (
            <Checkbox
              key={item.key}
              label={item.label}
              checked={dimensions.includes(item.key)}
              onCheckedChange={checked => toggleDimension(item.key, checked === true)}
              disabled={mutation.isPending}
            />
          ))}
        </div>

        <div>
          <label
            htmlFor="evaluation-threshold"
            className="mb-1 block text-sm font-medium text-gray-700"
          >
            问题标记阈值（0–100）
          </label>
          <Input
            id="evaluation-threshold"
            type="number"
            value={threshold}
            onChange={setThreshold}
            disabled={mutation.isPending}
          />
          <p className="mt-1 text-xs text-gray-500">
            低于阈值的维度会被标记为问题；总分 &lt; 70 进入人工复核。
          </p>
        </div>

        <div className="space-y-2 rounded border border-gray-200 p-3">
          <div>
            <span className="mb-1 block text-xs font-medium text-gray-700">抽样试跑范围</span>
            <Select
              ariaLabel="评估抽样范围"
              options={EVALUATION_SAMPLE_OPTIONS}
              value={sampleLimit}
              onChange={setSampleLimit}
              disabled={mutation.isPending}
            />
          </div>
          <div className="rounded bg-gray-50 px-3 py-2 text-xs text-gray-600">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>
                预计评估样本：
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
              建议大批量数据先抽样 20 条试跑验证效果；费用按常规对话长度估算，以实际模型账单为准。
            </p>
          </div>
        </div>
      </div>
    </Modal>
  )
}
