import { useCallback, useEffect, useState } from 'react'
import { LuCheck, LuSkipForward, LuX } from 'react-icons/lu'
import { Badge } from '../Badge'
import { Button } from '../Button'
import { Modal } from '../Modal'
import { formatDateTime } from '../../lib/format'
import { issueLabel } from '../../lib/issues'

const REVIEW_STATUS_META = {
  pending: { label: '待复核', variant: 'default' },
  approved: { label: '已通过', variant: 'success' },
  discarded: { label: '已丢弃', variant: 'error' },
}

/**
 * 沉浸式人工连续快筛弹窗：支持点击按钮或键盘 A（通过）/ D（丢弃）/ S（跳过）自动切下一条。
 * @param {{
 *   open: boolean,
 *   items: Object[],
 *   onClose: () => void,
 *   onDecision: (item: Object, status: 'approved'|'discarded') => Promise<void>|void,
 *   onOpenDetail?: (item: Object) => void,
 *   submitting?: boolean,
 * }} props
 */
export function QuickTriageModal({
  open,
  items = [],
  onClose,
  onDecision,
  onOpenDetail,
  submitting = false,
}) {
  const [index, setIndex] = useState(0)

  useEffect(() => {
    if (open) {
      setIndex(0)
    }
  }, [open])

  const currentItem = index < items.length ? items[index] : null

  const handleDecision = useCallback(
    async status => {
      if (!currentItem || submitting) return
      await onDecision(currentItem, status)
      setIndex(prev => prev + 1)
    },
    [currentItem, onDecision, submitting]
  )

  const handleSkip = useCallback(() => {
    if (!currentItem || submitting) return
    setIndex(prev => prev + 1)
  }, [currentItem, submitting])

  useEffect(() => {
    if (!open || !currentItem) return undefined
    const onKeyDown = event => {
      const tag = String(event.target?.tagName || '').toLowerCase()
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return
      const key = event.key.toLowerCase()
      if (key === 'a') {
        event.preventDefault()
        handleDecision('approved')
      } else if (key === 'd') {
        event.preventDefault()
        handleDecision('discarded')
      } else if (key === 's' || event.key === 'ArrowRight') {
        event.preventDefault()
        handleSkip()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, currentItem, handleDecision, handleSkip])

  const issues = Array.isArray(currentItem?.issues) ? currentItem.issues : []
  const hasOriginals = Boolean(
    currentItem?.original_user_message || currentItem?.original_ai_response
  )
  const statusMeta = REVIEW_STATUS_META[currentItem?.review_status] || REVIEW_STATUS_META.pending

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={currentItem ? `人工连续快筛（${index + 1} / ${items.length}）` : '人工连续快筛'}
      size="lg"
      footer={
        currentItem ? (
          <div className="flex w-full flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              {onOpenDetail ? (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    onClose()
                    onOpenDetail(currentItem)
                  }}
                >
                  打开详细编辑
                </Button>
              ) : null}
              <span className="hidden text-xs text-gray-400 sm:inline">
                快捷键：A 通过 · D 丢弃 · S 跳过
              </span>
            </div>
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                icon={<LuSkipForward className="h-3.5 w-3.5" />}
                disabled={submitting}
                onClick={handleSkip}
              >
                跳过 (S)
              </Button>
              <Button
                size="sm"
                variant="danger"
                icon={<LuX className="h-3.5 w-3.5" />}
                loading={submitting}
                onClick={() => handleDecision('discarded')}
              >
                丢弃 (D)
              </Button>
              <Button
                size="sm"
                icon={<LuCheck className="h-3.5 w-3.5" />}
                loading={submitting}
                onClick={() => handleDecision('approved')}
              >
                通过 (A)
              </Button>
            </div>
          </div>
        ) : (
          <Button onClick={onClose}>完成并返回</Button>
        )
      }
    >
      {!currentItem ? (
        <div className="py-10 text-center">
          <p className="text-base font-medium text-gray-900">
            {items.length === 0 ? '当前列表暂无可快筛的记录' : '本批清洗记录已全部快筛完毕'}
          </p>
          <p className="mt-1 text-xs text-gray-500">关闭后可切换分页或筛选条件继续复核其他记录。</p>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-gray-50 px-3 py-2 text-xs text-gray-600">
            <div className="flex flex-wrap items-center gap-2">
              {currentItem.source_order != null ? (
                <Badge variant="info" size="sm">
                  #{currentItem.source_order}
                </Badge>
              ) : null}
              <span className="font-mono text-gray-500">
                {String(currentItem.dialogue_id || '').slice(0, 8)}
              </span>
              <span>{formatDateTime(currentItem.timestamp)}</span>
              <Badge variant={statusMeta.variant} size="sm">
                {statusMeta.label}
              </Badge>
            </div>
            <div className="flex items-center gap-2">
              <span>
                质量分：
                <strong className="font-mono text-gray-900">
                  {Number(currentItem.quality_score ?? 0).toFixed(1)}
                </strong>
              </span>
            </div>
          </div>

          {issues.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5">
              {issues.map(code => (
                <Badge key={code} variant="warning" size="sm">
                  {issueLabel(code)}
                </Badge>
              ))}
            </div>
          ) : null}

          <div className="grid gap-3 md:grid-cols-2">
            <div className="rounded-lg border border-gray-200 bg-white p-3.5">
              <h4 className="mb-1.5 text-xs font-semibold text-gray-500">用户消息</h4>
              <p className="whitespace-pre-wrap text-sm text-gray-900">
                {currentItem.user_message || '（空）'}
              </p>
            </div>
            <div className="rounded-lg border border-gray-200 bg-white p-3.5">
              <h4 className="mb-1.5 text-xs font-semibold text-gray-500">AI 回复</h4>
              <p className="whitespace-pre-wrap text-sm text-gray-900">
                {currentItem.ai_response || '（空）'}
              </p>
            </div>
          </div>

          {hasOriginals ? (
            <div className="rounded-lg border border-warning-200 bg-warning-50/50 p-3 text-xs">
              <p className="font-medium text-warning-800">清洗 / 脱敏前原文</p>
              {currentItem.original_user_message ? (
                <p className="mt-1 whitespace-pre-wrap text-gray-700">
                  用户：{currentItem.original_user_message}
                </p>
              ) : null}
              {currentItem.original_ai_response ? (
                <p className="mt-1 whitespace-pre-wrap text-gray-700">
                  回复：{currentItem.original_ai_response}
                </p>
              ) : null}
            </div>
          ) : null}
        </div>
      )}
    </Modal>
  )
}
