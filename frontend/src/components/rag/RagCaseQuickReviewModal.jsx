import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  LuArrowLeft,
  LuArrowRight,
  LuCheck,
  LuExternalLink,
  LuPlay,
  LuSkipForward,
  LuX,
} from 'react-icons/lu'
import { Badge } from '../Badge'
import { Button } from '../Button'
import { Input } from '../Input'
import { Modal } from '../Modal'
import { MetricTooltip } from './MetricHint'
import { getErrorMessage } from '../../lib/errorMessages'
import {
  caseVerdictMeta,
  evaluateCaseGate,
  formatScore,
  itemDisplayLabel,
  metricMeta,
  ROOT_CAUSE_OPTIONS,
  SYMPTOM_TAG_OPTIONS,
} from '../../lib/ragEvaluation'

function lookupMap(collection, key) {
  if (!collection || !key) return undefined
  if (collection instanceof Map) return collection.get(key)
  return collection[key]
}

function isEditableTarget(target) {
  if (!target || typeof target.tagName !== 'string') return false
  const tag = target.tagName.toUpperCase()
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable
}

/**
 * Badcase 连续快筛弹窗：支持 P（通过）/ F（确认 Badcase）/ S（跳过）快捷键、
 * 指标阈值对比 chips 与根因标签一键归因。
 */
export function RagCaseQuickReviewModal({
  open,
  onClose,
  runId,
  cases = [],
  itemMap,
  reviewMap,
  thresholds,
  canWrite = true,
  submitting = false,
  onSubmitReview,
}) {
  const [index, setIndex] = useState(0)
  const [rootCause, setRootCause] = useState('')
  const [symptomTag, setSymptomTag] = useState('')
  const [note, setNote] = useState('')
  const [errorMessage, setErrorMessage] = useState('')
  const [doneMessage, setDoneMessage] = useState('')

  useEffect(() => {
    if (open) {
      setIndex(0)
      setErrorMessage('')
      setDoneMessage('')
    }
  }, [open])

  const current = cases[index] || null
  const currentItem = useMemo(
    () => (current ? lookupMap(itemMap, current.itemId) : null),
    [current, itemMap]
  )
  const currentReview = useMemo(
    () => (current ? lookupMap(reviewMap, current.itemId) : null),
    [current, reviewMap]
  )
  const currentGate = useMemo(
    () => (current ? evaluateCaseGate(current, thresholds) : null),
    [current, thresholds]
  )

  const currentItemId = current?.itemId || ''

  useEffect(() => {
    setDoneMessage('')
  }, [currentItemId, open])

  useEffect(() => {
    if (!currentItemId) return
    setRootCause(currentReview?.root_cause || '')
    setSymptomTag(currentReview?.symptom_tag || '')
    setNote(currentReview?.note || '')
    setErrorMessage('')
  }, [currentItemId, currentReview])

  const handleAdvance = useCallback(() => {
    if (index + 1 < cases.length) {
      setIndex(prev => prev + 1)
    } else {
      setDoneMessage('已完成当前队列最后一条 Case 的筛查。')
    }
  }, [cases.length, index])

  const handleSubmit = useCallback(
    async verdict => {
      if (!current || !canWrite || submitting || typeof onSubmitReview !== 'function') return
      setErrorMessage('')
      setDoneMessage('')
      try {
        await onSubmitReview(current.itemId, {
          verdict,
          root_cause: verdict === 'fail' ? rootCause || 'other' : null,
          ...(verdict === 'fail' && symptomTag ? { symptom_tag: symptomTag } : {}),
          note: note.trim() || null,
        })
        handleAdvance()
      } catch (err) {
        setErrorMessage(getErrorMessage(err))
      }
    },
    [canWrite, current, handleAdvance, note, onSubmitReview, rootCause, submitting, symptomTag]
  )

  const handleSkip = useCallback(() => {
    if (!current) return
    handleAdvance()
  }, [current, handleAdvance])

  useEffect(() => {
    if (!open) return undefined
    const onKeyDown = event => {
      if (event.ctrlKey || event.metaKey || event.altKey) return
      if (isEditableTarget(event.target)) return
      const key = event.key.toLowerCase()
      if (key === 'p' && canWrite && !submitting && current) {
        event.preventDefault()
        handleSubmit('pass')
      } else if (key === 'f' && canWrite && !submitting && current) {
        event.preventDefault()
        handleSubmit('fail')
      } else if (key === 's' && current) {
        event.preventDefault()
        handleSkip()
      } else if (event.key === 'ArrowLeft' && index > 0) {
        event.preventDefault()
        setIndex(prev => Math.max(0, prev - 1))
      } else if (event.key === 'ArrowRight' && index + 1 < cases.length) {
        event.preventDefault()
        setIndex(prev => Math.min(cases.length - 1, prev + 1))
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [canWrite, cases.length, current, handleSkip, handleSubmit, index, open, submitting])

  const verdictMeta = caseVerdictMeta(currentReview?.verdict || 'pending')
  const metricEntries = current ? Object.entries(current.metrics || {}) : []

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={
        cases.length > 0 ? `Badcase 连续快筛（${index + 1} / ${cases.length}）` : 'Badcase 连续快筛'
      }
      size="lg"
      footer={
        <div className="flex w-full flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={!current || index === 0}
              icon={<LuArrowLeft className="h-3.5 w-3.5" />}
              onClick={() => setIndex(prev => Math.max(0, prev - 1))}
            >
              上一条
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={!current}
              icon={<LuSkipForward className="h-3.5 w-3.5" />}
              onClick={handleSkip}
            >
              跳过 (S)
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={!current || index + 1 >= cases.length}
              icon={<LuArrowRight className="h-3.5 w-3.5" />}
              onClick={() => setIndex(prev => Math.min(cases.length - 1, prev + 1))}
            >
              下一条
            </Button>
          </div>
          <div className="flex items-center gap-2">
            {canWrite && current ? (
              <>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={submitting}
                  icon={<LuCheck className="h-3.5 w-3.5" />}
                  onClick={() => handleSubmit('pass')}
                >
                  判定通过 (P)
                </Button>
                <Button
                  size="sm"
                  loading={submitting}
                  icon={<LuX className="h-3.5 w-3.5" />}
                  onClick={() => handleSubmit('fail')}
                >
                  确认 Badcase (F)
                </Button>
              </>
            ) : null}
            <Button variant="outline" size="sm" onClick={onClose}>
              关闭
            </Button>
          </div>
        </div>
      }
    >
      {!current ? (
        <p className="py-6 text-center text-sm text-gray-500">当前筛选条件下没有待快筛的 Case。</p>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-gray-200 bg-gray-50 px-3 py-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={verdictMeta.variant} size="sm">
                {verdictMeta.label}
              </Badge>
              {currentGate?.isBadcase ? (
                <Badge variant="error" size="sm">
                  未达门禁阈值（{currentGate.failedMetrics.length} 项）
                </Badge>
              ) : currentGate?.passed ? (
                <Badge variant="success" size="sm">
                  指标全部达标
                </Badge>
              ) : null}
              <span className="text-xs text-gray-500">
                {itemDisplayLabel(currentItem, current.itemId)}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Link
                to={`/rag-evaluations/playground?run_id=${runId}&item_id=${current.itemId}`}
                onClick={onClose}
                className="inline-flex items-center gap-1 text-xs font-medium text-gray-600 hover:text-primary-600"
              >
                <LuPlay className="h-3.5 w-3.5" aria-hidden="true" />
                Playground 调试
              </Link>
              <Link
                to={`/rag-evaluations/${runId}/cases/${current.itemId}`}
                onClick={onClose}
                className="inline-flex items-center gap-1 text-xs font-medium text-primary-600 hover:text-primary-700"
              >
                打开详细 Case
                <LuExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>
          </div>

          <div className="space-y-3 rounded-md border border-gray-200 bg-white p-3.5">
            <div>
              <p className="text-[11px] font-medium uppercase tracking-wide text-gray-400">
                问题（Question）
              </p>
              <p className="mt-1 whitespace-pre-wrap text-sm font-medium text-gray-900">
                {currentItem?.query || '（数据集条目未返回问题文本，请打开详细 Case 查看 Trace）'}
              </p>
            </div>
            {currentItem?.gold_answer ? (
              <div>
                <p className="text-[11px] font-medium uppercase tracking-wide text-gray-400">
                  参考答案（Gold Answer）
                </p>
                <p className="mt-1 whitespace-pre-wrap text-xs text-gray-700">
                  {currentItem.gold_answer}
                </p>
              </div>
            ) : null}
          </div>

          <div>
            <p className="mb-1.5 text-xs font-medium text-gray-700">指标得分 vs 阈值门禁</p>
            <div className="flex flex-wrap gap-2">
              {metricEntries.map(([metric, entry]) => {
                const meta = metricMeta(metric)
                const threshold = thresholds?.[metric]
                const isErr =
                  entry.status === 'invalid' ||
                  entry.status === 'failed' ||
                  (typeof threshold === 'number' &&
                    entry.status === 'evaluated' &&
                    typeof entry.score === 'number' &&
                    entry.score < threshold)
                const isOk =
                  entry.status === 'evaluated' &&
                  typeof entry.score === 'number' &&
                  (typeof threshold !== 'number' || entry.score >= threshold)
                return (
                  <MetricTooltip key={metric} metricName={metric}>
                    <span
                      tabIndex={0}
                      className={`inline-flex cursor-help items-center gap-1.5 rounded border px-2.5 py-1 text-xs font-medium ${
                        isErr
                          ? 'border-error-200 bg-error-50 text-error-700'
                          : isOk
                            ? 'border-success-200 bg-success-50 text-success-700'
                            : 'border-gray-200 bg-gray-50 text-gray-600'
                      }`}
                    >
                      <span>
                        {meta.zhName}({meta.short})
                      </span>
                      <span className="font-mono">
                        {entry.status === 'evaluated' ? formatScore(entry.score, 2) : entry.status}
                      </span>
                      {typeof threshold === 'number' ? (
                        <span className="text-[11px] opacity-75">
                          / {formatScore(threshold, 2)}
                        </span>
                      ) : null}
                    </span>
                  </MetricTooltip>
                )
              })}
            </div>
          </div>

          <div>
            <p className="mb-1.5 text-xs font-medium text-gray-700">
              Badcase 根因归因（确认 Badcase 时必填/默认「其他原因」）
            </p>
            <div className="flex flex-wrap gap-2">
              {ROOT_CAUSE_OPTIONS.map(option => {
                const active = rootCause === option.value
                return (
                  <button
                    key={option.value}
                    type="button"
                    disabled={!canWrite}
                    onClick={() =>
                      setRootCause(prev => (prev === option.value ? '' : option.value))
                    }
                    className={`rounded-full border px-3 py-1 text-xs transition-colors ${
                      active
                        ? 'border-primary-500 bg-primary-50 font-medium text-primary-700'
                        : 'border-gray-200 bg-white text-gray-700 hover:border-gray-300 hover:bg-gray-50'
                    }`}
                  >
                    {option.label}
                  </button>
                )
              })}
            </div>
          </div>

          <div>
            <p className="mb-1.5 text-xs font-medium text-gray-700">
              黑盒表型症状标签（可选，适用于无引用片段场景）
            </p>
            <div className="flex flex-wrap gap-1.5">
              {SYMPTOM_TAG_OPTIONS.map(option => {
                const active = symptomTag === option.value
                return (
                  <button
                    key={option.value}
                    type="button"
                    disabled={!canWrite}
                    onClick={() =>
                      setSymptomTag(prev => (prev === option.value ? '' : option.value))
                    }
                    className={`rounded-full border px-2.5 py-0.5 text-[11px] transition-colors ${
                      active
                        ? 'border-warning-500 bg-warning-50 font-medium text-warning-800'
                        : 'border-gray-200 bg-white text-gray-600 hover:border-gray-300 hover:bg-gray-50'
                    }`}
                  >
                    {option.label}
                  </button>
                )
              })}
            </div>
          </div>

          <div>
            <label
              className="mb-1 block text-xs font-medium text-gray-700"
              htmlFor="quick-review-note"
            >
              复核备注（可选）
            </label>
            <Input
              id="quick-review-note"
              value={note}
              onChange={setNote}
              disabled={!canWrite}
              placeholder="补充原因、缺失知识点或召回偏差说明..."
            />
          </div>

          {errorMessage ? (
            <p role="alert" className="text-xs text-error-700">
              {errorMessage}
            </p>
          ) : null}
          {doneMessage ? (
            <p role="status" className="text-xs text-success-700">
              {doneMessage}
            </p>
          ) : null}

          <p className="text-[11px] text-gray-400">
            快捷键：P 判定通过 · F 确认 Badcase · S 跳过 · 左右方向键切换
          </p>
        </div>
      )}
    </Modal>
  )
}
