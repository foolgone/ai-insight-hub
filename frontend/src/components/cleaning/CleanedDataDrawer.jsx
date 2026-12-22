import { useEffect, useState } from 'react'
import { Button } from '../Button'
import { Drawer } from '../Drawer'
import { Badge } from '../Badge'
import { Input } from '../Input'
import { Select } from '../Select'
import { formatDateTime } from '../../lib/format'
import { hasStructureIssue, issueLabel } from '../../lib/issues'

const REVIEW_STATUS_META = {
  pending: { label: '待复核', variant: 'default' },
  approved: { label: '已通过', variant: 'success' },
  discarded: { label: '已丢弃', variant: 'error' },
}

const REVIEW_STATUS_OPTIONS = [
  { value: 'pending', label: '待复核' },
  { value: 'approved', label: '已通过' },
  { value: 'discarded', label: '已丢弃（不进入下游评估）' },
]

function Section({ title, children }) {
  return (
    <section className="space-y-1.5">
      <h3 className="text-sm font-semibold text-gray-900">{title}</h3>
      <div className="text-sm text-gray-600">{children}</div>
    </section>
  )
}

/**
 * 清洗结果详情与人工复核抽屉（F-208）：展示脱敏/清洗前后对比、支持单条内联修正与审核状态流转。
 * @param {{
 *   item: Object|null,
 *   open: boolean,
 *   onClose: () => void,
 *   onReviewSave?: (payload: Object) => Promise<void>|void,
 *   saving?: boolean,
 * }} props
 */
export function CleanedDataDrawer({ item, open, onClose, onReviewSave = null, saving = false }) {
  const [userMessage, setUserMessage] = useState('')
  const [aiResponse, setAiResponse] = useState('')
  const [qualityScore, setQualityScore] = useState('')
  const [reviewStatus, setReviewStatus] = useState('pending')
  const [reviewNote, setReviewNote] = useState('')

  useEffect(() => {
    if (!item) return
    setUserMessage(item.user_message || '')
    setAiResponse(item.ai_response || '')
    setQualityScore(
      item.quality_score !== undefined && item.quality_score !== null
        ? String(Number(item.quality_score).toFixed(1))
        : ''
    )
    setReviewStatus(item.review_status || 'pending')
    setReviewNote(item.review_note || '')
  }, [item])

  if (!item) return null

  const issues = Array.isArray(item.issues) ? item.issues : []
  const metadata = item.metadata && typeof item.metadata === 'object' ? item.metadata : {}
  const statusMeta = REVIEW_STATUS_META[item.review_status] || REVIEW_STATUS_META.pending
  const hasOriginals = Boolean(item.original_user_message || item.original_ai_response)

  const submitReview = async (overrideStatus = null) => {
    if (!onReviewSave) return
    const nextStatus = overrideStatus || reviewStatus
    const parsedScore = qualityScore === '' ? undefined : Number(qualityScore)
    const payload = {
      user_message: userMessage,
      ai_response: aiResponse,
      review_status: nextStatus,
      review_note: reviewNote.trim() || null,
      ...(parsedScore !== undefined && !Number.isNaN(parsedScore)
        ? { quality_score: Math.min(100, Math.max(0, parsedScore)) }
        : {}),
    }
    await onReviewSave(payload)
  }

  return (
    <Drawer open={open} onClose={onClose} title="清洗结果详情">
      <div className="space-y-5">
        {hasStructureIssue(issues) ? (
          <div
            role="status"
            className="rounded border border-warning-200 bg-warning-50 px-3 py-2 text-xs text-warning-800"
          >
            {issues.includes('structure_unparsed')
              ? '这条录音已完成转写，但没有切分出问答对（保留整段文本）。'
              : '这条录音只有部分内容切分成功，剩余内容保留为整段文本。'}
            可在「数据清洗」页重试该任务重新切分；转写结果会复用，不会重复消耗转写额度。
          </div>
        ) : null}

        <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500">
          {item.source_order != null ? (
            <Badge variant="info" size="sm">
              序号：#{item.source_order}
            </Badge>
          ) : null}
          <span>对话 ID：{item.dialogue_id}</span>
          <span>时间：{formatDateTime(item.timestamp)}</span>
          <Badge variant={statusMeta.variant} size="sm">
            {statusMeta.label}
          </Badge>
          {hasOriginals ? (
            <Badge variant="info" size="sm">
              保留脱敏前原文
            </Badge>
          ) : null}
        </div>

        <Section title="用户消息">
          <p className="whitespace-pre-wrap rounded bg-gray-50 p-3">{item.user_message}</p>
        </Section>

        <Section title="AI 回复">
          <p className="whitespace-pre-wrap rounded bg-gray-50 p-3">{item.ai_response}</p>
        </Section>

        {hasOriginals ? (
          <Section title="清洗 / 脱敏前原文对比">
            <div className="space-y-2 rounded-lg border border-warning-200 bg-warning-50/50 p-3 text-xs">
              {item.original_user_message ? (
                <div>
                  <span className="font-medium text-warning-800">原始用户消息：</span>
                  <p className="mt-0.5 whitespace-pre-wrap text-gray-700">
                    {item.original_user_message}
                  </p>
                </div>
              ) : null}
              {item.original_ai_response ? (
                <div>
                  <span className="font-medium text-warning-800">原始 AI 回复：</span>
                  <p className="mt-0.5 whitespace-pre-wrap text-gray-700">
                    {item.original_ai_response}
                  </p>
                </div>
              ) : null}
            </div>
          </Section>
        ) : null}

        <Section title="质量与问题">
          <div className="flex items-center gap-2">
            <span>质量分：{Number(item.quality_score ?? 0).toFixed(1)}</span>
            {issues.length > 0 ? (
              <Badge variant="warning" size="sm">
                {issues.length} 个问题
              </Badge>
            ) : (
              <Badge variant="success" size="sm">
                无问题
              </Badge>
            )}
          </div>
          {issues.length > 0 ? (
            <ul className="mt-2 list-inside list-disc space-y-1 text-xs text-gray-600">
              {issues.map(issue => (
                <li key={issue}>{issueLabel(issue)}</li>
              ))}
            </ul>
          ) : null}
        </Section>

        {onReviewSave && item.id ? (
          <Section title="人工复核与修正">
            <div className="space-y-3 rounded-lg border border-gray-200 bg-gray-50/50 p-3.5">
              <div>
                <label className="mb-1 block text-xs font-medium text-gray-700">修正用户消息</label>
                <textarea
                  aria-label="编辑用户消息"
                  rows={3}
                  value={userMessage}
                  onChange={event => setUserMessage(event.target.value)}
                  disabled={saving}
                  className="w-full rounded border border-gray-300 bg-white px-2.5 py-2 text-xs text-gray-800 focus:border-primary-500 focus:outline-none focus:ring-2 focus:ring-primary-500/30"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-gray-700">修正 AI 回复</label>
                <textarea
                  aria-label="编辑 AI 回复"
                  rows={3}
                  value={aiResponse}
                  onChange={event => setAiResponse(event.target.value)}
                  disabled={saving}
                  className="w-full rounded border border-gray-300 bg-white px-2.5 py-2 text-xs text-gray-800 focus:border-primary-500 focus:outline-none focus:ring-2 focus:ring-primary-500/30"
                />
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <span className="mb-1 block text-xs font-medium text-gray-700">
                    质量分（0–100）
                  </span>
                  <Input
                    type="number"
                    aria-label="人工修正质量分"
                    value={qualityScore}
                    onChange={setQualityScore}
                    disabled={saving}
                  />
                </div>
                <div>
                  <span className="mb-1 block text-xs font-medium text-gray-700">审核状态</span>
                  <Select
                    ariaLabel="单条审核状态"
                    options={REVIEW_STATUS_OPTIONS}
                    value={reviewStatus}
                    onChange={setReviewStatus}
                    disabled={saving}
                  />
                </div>
              </div>

              <div>
                <span className="mb-1 block text-xs font-medium text-gray-700">复核备注</span>
                <Input
                  aria-label="复核备注"
                  value={reviewNote}
                  onChange={setReviewNote}
                  placeholder="可选：说明修正原因或丢弃理由"
                  disabled={saving}
                />
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <Button size="sm" loading={saving} onClick={() => submitReview()}>
                  保存修改
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={saving}
                  onClick={() => submitReview('approved')}
                >
                  标记通过
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={saving}
                  onClick={() => submitReview('discarded')}
                >
                  丢弃脏数据
                </Button>
              </div>
            </div>
          </Section>
        ) : null}

        {Object.keys(metadata).length > 0 ? (
          <Section title="元数据">
            <dl className="space-y-1 text-xs">
              {Object.entries(metadata).map(([key, value]) => (
                <div key={key} className="flex justify-between gap-3">
                  <dt className="text-gray-500">{key}</dt>
                  <dd className="text-right text-gray-700">{String(value)}</dd>
                </div>
              ))}
            </dl>
          </Section>
        ) : null}
      </div>
    </Drawer>
  )
}
