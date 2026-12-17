import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { LuCheck, LuExternalLink, LuShieldAlert, LuTrash2, LuX } from 'react-icons/lu'
import { Button } from '../Button'
import { Select } from '../Select'
import { useCancelCopilotAction, useConfirmCopilotAction } from '../../hooks/useCopilot'
import { getErrorMessage } from '../../lib/errorMessages'
import { notify } from '../../lib/toast'

const STATUS_STYLE = {
  pending: 'border-amber-200 bg-amber-50 text-amber-800',
  executed: 'border-success-200 bg-success-50 text-success-700',
  cancelled: 'border-gray-200 bg-gray-100 text-gray-600',
  failed: 'border-error-200 bg-error-50 text-error-700',
}

const STATUS_LABEL = {
  pending: '待确认',
  executed: '已执行',
  cancelled: '已取消',
  failed: '执行失败',
}

const SCOPE_OPTIONS = [
  { value: 'both', label: '门禁失败或人工标错（推荐）' },
  { value: 'gate_failed', label: '仅门禁未达标' },
  { value: 'review_failed', label: '仅人工复核判错' },
]

const RETRIEVAL_MODE_OPTIONS = [
  { value: 'hybrid', label: 'Hybrid（混合）' },
  { value: 'vector', label: 'Vector（向量）' },
  { value: 'keyword', label: 'Keyword（关键词）' },
]

const REVIEW_STATUS_OPTIONS = [
  { value: 'approved', label: '批量通过（approved）' },
  { value: 'discarded', label: '批量丢弃（discarded）' },
]

const PRIORITY_OPTIONS = [
  { value: 'high', label: '高优先级（high）' },
  { value: 'medium', label: '中优先级（medium）' },
  { value: 'low', label: '低优先级（low）' },
]

function formatResultText(actionType, result) {
  if (!result) return '已完成执行'
  if (actionType === 'rerun_badcases') {
    return `已发起回归 Run（共 ${result.total_items ?? '-'} 题，状态：${result.status || 'pending'}）`
  }
  if (actionType === 'add_qa_draft_items' || actionType === 'extract_qa_draft_items') {
    return `已写入「${result.dataset_name || 'QA 数据集'}」v${result.version_number ?? '-'}（新增 ${result.inserted_count ?? 0} 条${result.created_draft_version ? '，已自动建草稿版本' : ''}）`
  }
  if (actionType === 'record_knowledge_gap') {
    return `已登记知识缺口：${result.question || '见知识盲区台账'}`
  }
  if (actionType === 'batch_review_cleaned_data') {
    return `已批量更新 ${result.updated_count ?? 0} 条记录为 ${result.review_status || ''}`
  }
  return '已完成执行'
}

/**
 * HITL 人工确认动作卡片（Phase 5B）：展示影响预览、支持提交前参数微调、确认执行或取消。
 */
export function CopilotActionCard({ card, onCardChange }) {
  const [localCard, setLocalCard] = useState(card)
  const [draftPayload, setDraftPayload] = useState(() => structuredClone(card?.payload || {}))
  const [actionError, setActionError] = useState('')

  const confirmMutation = useConfirmCopilotAction()
  const cancelMutation = useCancelCopilotAction()

  useEffect(() => {
    setLocalCard(card)
    setDraftPayload(structuredClone(card?.payload || {}))
    setActionError('')
  }, [card])

  if (!localCard) return null

  const status = localCard.status || 'pending'
  const isPending = status === 'pending'
  const preview = localCard.preview || {}
  const actionType = localCard.action_type
  const isGrayboxRerun =
    actionType === 'rerun_badcases' && preview.epistemic_boundary !== 'blackbox_only'

  const itemsList = Array.isArray(draftPayload.items) ? draftPayload.items : []
  const disableConfirm =
    (actionType === 'add_qa_draft_items' || actionType === 'extract_qa_draft_items') &&
    itemsList.length === 0

  const handleConfirm = async () => {
    setActionError('')
    try {
      const updated = await confirmMutation.mutateAsync({
        actionId: localCard.action_id,
        payloadOverride: draftPayload,
      })
      setLocalCard(updated)
      onCardChange?.(updated)
    } catch (err) {
      const msg = getErrorMessage(err)
      setActionError(msg)
      notify.error(msg)
    }
  }

  const handleCancel = async () => {
    setActionError('')
    try {
      const updated = await cancelMutation.mutateAsync(localCard.action_id)
      setLocalCard(updated)
      onCardChange?.(updated)
    } catch (err) {
      const msg = getErrorMessage(err)
      setActionError(msg)
      notify.error(msg)
    }
  }

  const availableDatasets = Array.isArray(preview.available_datasets)
    ? preview.available_datasets
    : []
  const datasetOptions = [
    { value: '', label: '新建独立数据集（默认）' },
    ...availableDatasets.map(ds => ({ value: ds.id, label: `追加至：${ds.name}` })),
  ]

  return (
    <div
      data-testid={`copilot-action-card-${localCard.action_id}`}
      className="mt-3 rounded-lg border border-gray-200 bg-gray-50/80 p-3 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-semibold text-gray-900">{localCard.title}</span>
          {localCard.risk_level === 'medium' ? (
            <span className="inline-flex items-center gap-1 rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
              <LuShieldAlert className="h-3 w-3" aria-hidden="true" />
              需确认
            </span>
          ) : null}
        </div>
        <span
          className={`rounded border px-2 py-0.5 text-[11px] font-medium ${
            STATUS_STYLE[status] || STATUS_STYLE.pending
          }`}
        >
          {STATUS_LABEL[status] || status}
        </span>
      </div>

      {localCard.summary ? <p className="mt-1.5 text-gray-600">{localCard.summary}</p> : null}

      {isPending ? (
        <div className="mt-2.5 space-y-2.5 rounded border border-gray-200/80 bg-white p-2.5">
          {actionType === 'rerun_badcases' ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-gray-500">
                <span>预计重跑 {preview.matched_count ?? '-'} 题</span>
                {Array.isArray(preview.sample_item_keys) && preview.sample_item_keys.length > 0 ? (
                  <span className="font-mono">{preview.sample_item_keys.join(', ')}</span>
                ) : null}
              </div>
              {preview.boundary_note ? (
                <p className="rounded bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
                  {preview.boundary_note}
                </p>
              ) : null}
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                <div>
                  <span className="mb-1 block text-[11px] text-gray-600">回归范围</span>
                  <Select
                    ariaLabel="回归范围"
                    options={SCOPE_OPTIONS}
                    value={draftPayload.scope || 'both'}
                    onChange={scope => setDraftPayload(prev => ({ ...prev, scope }))}
                  />
                </div>
                <label className="block">
                  <span className="mb-1 block text-[11px] text-gray-600">top_k（1–50）</span>
                  <input
                    type="number"
                    min={1}
                    max={50}
                    value={draftPayload.top_k ?? ''}
                    placeholder="沿用原配置"
                    onChange={e =>
                      setDraftPayload(prev => ({
                        ...prev,
                        top_k: e.target.value ? Number(e.target.value) : null,
                      }))
                    }
                    className="h-10 w-full rounded border border-gray-300 px-2.5 text-xs"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block text-[11px] text-gray-600">Temperature（0–1）</span>
                  <input
                    type="number"
                    min={0}
                    max={1}
                    step={0.1}
                    value={draftPayload.temperature ?? ''}
                    placeholder="沿用原配置"
                    onChange={e =>
                      setDraftPayload(prev => ({
                        ...prev,
                        temperature: e.target.value === '' ? null : Number(e.target.value),
                      }))
                    }
                    className="h-10 w-full rounded border border-gray-300 px-2.5 text-xs"
                  />
                </label>
              </div>
              {isGrayboxRerun ? (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <div>
                    <span className="mb-1 block text-[11px] text-gray-600">检索模式</span>
                    <Select
                      ariaLabel="检索模式"
                      options={RETRIEVAL_MODE_OPTIONS}
                      value={draftPayload.retrieval_mode || ''}
                      placeholder="沿用原配置"
                      onChange={retrieval_mode =>
                        setDraftPayload(prev => ({ ...prev, retrieval_mode }))
                      }
                    />
                  </div>
                  <label className="block">
                    <span className="mb-1 block text-[11px] text-gray-600">
                      Hybrid Alpha（0–1）
                    </span>
                    <input
                      type="number"
                      min={0}
                      max={1}
                      step={0.05}
                      value={draftPayload.hybrid_alpha ?? ''}
                      placeholder="沿用原配置"
                      onChange={e =>
                        setDraftPayload(prev => ({
                          ...prev,
                          hybrid_alpha: e.target.value === '' ? null : Number(e.target.value),
                        }))
                      }
                      className="h-10 w-full rounded border border-gray-300 px-2.5 text-xs"
                    />
                  </label>
                </div>
              ) : null}
              <label className="block">
                <span className="mb-1 block text-[11px] text-gray-600">系统提示词覆盖（可选）</span>
                <textarea
                  rows={2}
                  value={draftPayload.system_prompt || ''}
                  onChange={e =>
                    setDraftPayload(prev => ({ ...prev, system_prompt: e.target.value }))
                  }
                  placeholder="留空则沿用原 Run 提示词"
                  className="w-full rounded border border-gray-300 px-2.5 py-1.5 text-xs"
                />
              </label>
            </>
          ) : null}

          {actionType === 'batch_review_cleaned_data' ? (
            <>
              <div className="text-[11px] text-gray-600">
                数据源：{preview.datasource_name || '-'} · 预计影响{' '}
                <strong className="text-gray-900">{preview.matched_count ?? 0}</strong> 条记录
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <div>
                  <span className="mb-1 block text-[11px] text-gray-600">审核结论</span>
                  <Select
                    ariaLabel="审核结论"
                    options={REVIEW_STATUS_OPTIONS}
                    value={draftPayload.review_status || 'approved'}
                    onChange={review_status =>
                      setDraftPayload(prev => ({ ...prev, review_status }))
                    }
                  />
                </div>
                <label className="block">
                  <span className="mb-1 block text-[11px] text-gray-600">审核备注（可选）</span>
                  <input
                    type="text"
                    value={draftPayload.review_note || ''}
                    onChange={e =>
                      setDraftPayload(prev => ({ ...prev, review_note: e.target.value }))
                    }
                    placeholder="填写批量复核说明"
                    className="h-10 w-full rounded border border-gray-300 px-2.5 text-xs"
                  />
                </label>
              </div>
            </>
          ) : null}

          {actionType === 'add_qa_draft_items' || actionType === 'extract_qa_draft_items' ? (
            <>
              {actionType === 'extract_qa_draft_items' ? (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <div>
                    <span className="mb-1 block text-[11px] text-gray-600">目标 QA 数据集</span>
                    <Select
                      ariaLabel="目标 QA 数据集"
                      options={datasetOptions}
                      value={draftPayload.dataset_id || ''}
                      onChange={dataset_id =>
                        setDraftPayload(prev => ({ ...prev, dataset_id: dataset_id || null }))
                      }
                    />
                  </div>
                  {!draftPayload.dataset_id ? (
                    <label className="block">
                      <span className="mb-1 block text-[11px] text-gray-600">新建数据集名称</span>
                      <input
                        type="text"
                        value={draftPayload.new_dataset_name || ''}
                        onChange={e =>
                          setDraftPayload(prev => ({
                            ...prev,
                            new_dataset_name: e.target.value,
                          }))
                        }
                        className="h-10 w-full rounded border border-gray-300 px-2.5 text-xs"
                      />
                    </label>
                  ) : null}
                </div>
              ) : (
                <div className="text-[11px] text-gray-600">
                  目标数据集：{preview.dataset_name || '-'}（
                  {preview.has_existing_draft
                    ? `追加到现有草稿 v${preview.target_draft_version}`
                    : '将自动创建草稿版本'}
                  ）
                </div>
              )}
              <ul className="max-h-40 space-y-1.5 overflow-y-auto">
                {itemsList.map((item, idx) => (
                  <li
                    key={`${idx}-${item.query?.slice(0, 12)}`}
                    className="flex items-start justify-between gap-2 rounded border border-gray-100 bg-gray-50 px-2 py-1.5"
                  >
                    <div className="min-w-0">
                      <p className="font-medium text-gray-800">{item.query}</p>
                      {item.expected_behavior === 'abstain' ? (
                        <span className="text-[10px] text-amber-700">期望行为：拒答</span>
                      ) : item.gold_answer ? (
                        <p className="truncate text-[11px] text-gray-500">
                          参考答案：{item.gold_answer}
                        </p>
                      ) : null}
                    </div>
                    <button
                      type="button"
                      aria-label={`移除第 ${idx + 1} 条考题`}
                      onClick={() =>
                        setDraftPayload(prev => ({
                          ...prev,
                          items: (prev.items || []).filter((_, i) => i !== idx),
                        }))
                      }
                      className="shrink-0 rounded p-1 text-gray-400 hover:bg-gray-200 hover:text-gray-700"
                    >
                      <LuTrash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            </>
          ) : null}

          {actionType === 'record_knowledge_gap' ? (
            <div className="space-y-2">
              {preview.query ? (
                <p className="rounded bg-gray-50 px-2 py-1.5 text-gray-700">
                  题目：{preview.query}
                </p>
              ) : null}
              <div className="sm:w-56">
                <span className="mb-1 block text-[11px] text-gray-600">缺口优先级</span>
                <Select
                  ariaLabel="缺口优先级"
                  options={PRIORITY_OPTIONS}
                  value={draftPayload.priority || 'high'}
                  onChange={priority => setDraftPayload(prev => ({ ...prev, priority }))}
                />
              </div>
            </div>
          ) : null}

          {actionError ? (
            <p role="alert" className="text-[11px] text-error-600">
              {actionError}
            </p>
          ) : null}

          <div className="flex items-center justify-end gap-2 pt-1">
            <Button
              variant="ghost"
              size="sm"
              icon={<LuX className="h-3.5 w-3.5" />}
              disabled={confirmMutation.isPending}
              loading={cancelMutation.isPending}
              onClick={handleCancel}
            >
              取消
            </Button>
            <Button
              size="sm"
              icon={<LuCheck className="h-3.5 w-3.5" />}
              disabled={disableConfirm || cancelMutation.isPending}
              loading={confirmMutation.isPending}
              onClick={handleConfirm}
            >
              确认执行
            </Button>
          </div>
        </div>
      ) : null}

      {status === 'executed' ? (
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded border border-success-200 bg-success-50/70 px-2.5 py-2 text-success-800">
          <span>{formatResultText(actionType, localCard.result)}</span>
          {localCard.result?.redirect_url ? (
            <Link
              to={localCard.result.redirect_url}
              className="inline-flex items-center gap-1 font-medium text-primary-700 underline hover:text-primary-800"
            >
              查看结果
              <LuExternalLink className="h-3 w-3" aria-hidden="true" />
            </Link>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
