import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { LuArrowLeft, LuInfo, LuPlay } from 'react-icons/lu'
import { AsyncState } from '../../components/common/AsyncState'
import { PageLoading } from '../../components/common/PageLoading'
import { Badge } from '../../components/Badge'
import { Button } from '../../components/Button'
import { Input } from '../../components/Input'
import { Select } from '../../components/Select'
import { MetricTooltip } from '../../components/rag/MetricHint'
import { RagBetaNotice } from '../../components/rag/RagBetaNotice'
import { usePermissions } from '../../hooks/usePermissions'
import { useDatasourceStore } from '../../stores/datasourceStore'
import {
  useDatasetItemQuery,
  usePromoteRagCaseToGap,
  useRagCaseReviewsQuery,
  useRagEvaluationQuery,
  useRagEvaluationResultsQuery,
  useRagTraceQuery,
  useUpsertRagCaseReview,
} from '../../hooks/useRagEvaluations'
import { getErrorMessage } from '../../lib/errorMessages'
import { formatDateTime } from '../../lib/format'
import {
  caseVerdictMeta,
  claimSupportMeta,
  claimsOf,
  formatScore,
  invalidReasonLabel,
  metricLabel,
  metricLayerMeta,
  metricMeta,
  quotesOf,
  resultStatusMeta,
  ROOT_CAUSE_OPTIONS,
  rootCauseLabel,
  shortId,
  SYMPTOM_TAG_OPTIONS,
  symptomTagLabel,
} from '../../lib/ragEvaluation'

const VERDICT_OPTIONS = [
  { label: '待复核（pending）', value: 'pending' },
  { label: '人工通过（pass）', value: 'pass' },
  { label: '确认 Badcase（fail）', value: 'fail' },
]

const ROOT_CAUSE_SELECT_OPTIONS = [{ label: '暂未指定归因', value: '' }, ...ROOT_CAUSE_OPTIONS]
const SYMPTOM_TAG_SELECT_OPTIONS = [{ label: '暂未指定症状', value: '' }, ...SYMPTOM_TAG_OPTIONS]

const PRIORITY_OPTIONS = [
  { label: '高优先级（high）', value: 'high' },
  { label: '中优先级（medium）', value: 'medium' },
  { label: '低优先级（low）', value: 'low' },
]

function Section({ title, description, children }) {
  return (
    <section className="rounded-md border border-gray-200 bg-white p-4">
      <div className="mb-3">
        <h2 className="text-sm font-semibold text-gray-900">{title}</h2>
        {description ? <p className="mt-1 text-xs text-gray-500">{description}</p> : null}
      </div>
      {children}
    </section>
  )
}

export default function RagEvaluationCaseDetail() {
  const { runId, itemId } = useParams()
  const { canWrite } = usePermissions()
  const currentDatasourceId = useDatasourceStore(state => state.currentId)
  const runQuery = useRagEvaluationQuery(runId)
  const run = runQuery.data

  const resultsQuery = useRagEvaluationResultsQuery(runId, {
    limit: 100,
    dataset_item_id: itemId,
  })
  const reviewsQuery = useRagCaseReviewsQuery(runId)
  const upsertReviewMutation = useUpsertRagCaseReview(runId)
  const promoteGapMutation = usePromoteRagCaseToGap(runId)
  const itemQuery = useDatasetItemQuery(run?.dataset_id, run?.dataset_version_id, itemId)

  const results = resultsQuery.data?.items || []
  const traceId = results.find(row => row.trace_id)?.trace_id
  const traceQuery = useRagTraceQuery(traceId)

  const existingReview = useMemo(
    () => (reviewsQuery.data?.items || []).find(row => row.dataset_item_id === itemId) || null,
    [itemId, reviewsQuery.data]
  )

  const [verdict, setVerdict] = useState('pending')
  const [rootCause, setRootCause] = useState('')
  const [symptomTag, setSymptomTag] = useState('')
  const [humanScore, setHumanScore] = useState('')
  const [note, setNote] = useState('')
  const [gapPriority, setGapPriority] = useState('high')
  const [reviewNotice, setReviewNotice] = useState('')
  const [reviewError, setReviewError] = useState('')

  useEffect(() => {
    if (!existingReview) return
    setVerdict(existingReview.verdict || 'pending')
    setRootCause(existingReview.root_cause || '')
    setSymptomTag(existingReview.symptom_tag || '')
    setHumanScore(
      typeof existingReview.human_score === 'number' ? String(existingReview.human_score) : ''
    )
    setNote(existingReview.note || '')
  }, [existingReview])

  const faithfulness = results.find(row => row.metric_name === 'faithfulness')
  const claims = useMemo(() => claimsOf(faithfulness), [faithfulness])
  const item = itemQuery.data
  const trace = traceQuery.data

  const handleSaveReview = async () => {
    setReviewNotice('')
    setReviewError('')
    let parsedScore = null
    if (humanScore.trim() !== '') {
      const numeric = Number(humanScore)
      if (!Number.isFinite(numeric) || numeric < 0 || numeric > 1) {
        setReviewError('人工复核分需在 0.0–1.0 之间')
        return
      }
      parsedScore = numeric
    }
    try {
      await upsertReviewMutation.mutateAsync({
        itemId,
        payload: {
          verdict,
          root_cause: rootCause || null,
          ...(symptomTag
            ? { symptom_tag: symptomTag }
            : existingReview?.symptom_tag
              ? { symptom_tag: null }
              : {}),
          human_score: parsedScore,
          note: note.trim() || null,
        },
      })
      setReviewNotice('人工复核结果已保存。')
    } catch (err) {
      setReviewError(getErrorMessage(err))
    }
  }

  const handlePromoteGap = async () => {
    setReviewNotice('')
    setReviewError('')
    const targetDatasourceId = currentDatasourceId || run?.retrieval_config?.datasource_id
    try {
      const result = await promoteGapMutation.mutateAsync({
        itemId,
        payload: {
          ...(targetDatasourceId ? { datasource_id: targetDatasourceId } : {}),
          priority: gapPriority,
        },
      })
      setReviewNotice(`已转为知识库缺口（Gap ${shortId(result?.gap_id)}）。`)
    } catch (err) {
      setReviewError(getErrorMessage(err))
    }
  }

  if (runQuery.isLoading || resultsQuery.isLoading) {
    return <PageLoading label="正在加载 Case 详情..." />
  }
  if (runQuery.isError) {
    return <AsyncState error={runQuery.error} onRetry={() => runQuery.refetch()} />
  }
  if (resultsQuery.isError) {
    return <AsyncState error={resultsQuery.error} onRetry={() => resultsQuery.refetch()} />
  }
  if (!results.length) {
    return (
      <section className="space-y-4">
        <Link to={`/rag-evaluations/${runId}`} className="text-sm text-primary-600">
          返回 Run 详情
        </Link>
        <p className="rounded-md border border-dashed border-gray-300 bg-white p-6 text-sm text-gray-500">
          该 Case 在本 Run 中没有指标结果。
        </p>
      </section>
    )
  }

  const hasInvalid = results.some(row => row.status === 'invalid')
  const issueRows = results.filter(row => row.status !== 'evaluated')

  return (
    <section className="space-y-6">
      <div>
        <Link
          to={`/rag-evaluations/${runId}`}
          className="inline-flex items-center gap-1 text-sm text-gray-500 hover:text-gray-700"
        >
          <LuArrowLeft className="h-4 w-4" aria-hidden="true" />
          返回 Run 详情
        </Link>
        <div className="mt-2 flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold text-gray-900 lg:text-3xl">Case 详情</h1>
            <p className="mt-1 text-xs text-gray-500">
              Run {shortId(runId)} · item {shortId(itemId)} ·{' '}
              {item?.item_key ? `${item.item_key} · ` : ''}
              {item?.category || '未分类'}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Link
              to={`/rag-evaluations/playground?run_id=${runId}&item_id=${itemId}`}
              className="inline-flex h-9 items-center gap-1.5 rounded border border-primary-300 bg-primary-50/70 px-3 text-xs font-medium text-primary-700 transition-colors hover:bg-primary-100"
            >
              <LuPlay className="h-3.5 w-3.5" aria-hidden="true" />在 Playground 重跑
            </Link>
            {traceId ? (
              <Link
                to={`/observability?rag_trace_id=${traceId}`}
                className="inline-flex h-9 items-center rounded border border-gray-300 bg-white px-3 text-xs font-medium text-primary-600 transition-colors hover:bg-gray-50"
              >
                查看链路 Trace
              </Link>
            ) : null}
          </div>
        </div>
      </div>

      <RagBetaNotice
        issues={issueRows.map(row => ({
          key: row.id,
          label: `${metricLabel(row.metric_name)} ${row.status}`,
          count: 1,
        }))}
      />

      <Section
        title="问题与答案"
        description="question / answer 来自本次 RAG Trace；gold_answer 来自数据集，仅作参考。"
      >
        <div className="space-y-4">
          <div>
            <p className="text-[11px] uppercase tracking-wide text-gray-400">Question</p>
            <p className="mt-1 whitespace-pre-wrap text-sm text-gray-900">
              {trace?.query || item?.query || '—'}
            </p>
          </div>
          <div>
            <p className="text-[11px] uppercase tracking-wide text-gray-400">Answer（RAG）</p>
            <p className="mt-1 whitespace-pre-wrap text-sm text-gray-900">
              {trace?.answer || '—（本次 Trace 没有 answer）'}
            </p>
          </div>
          <div>
            <p className="text-[11px] uppercase tracking-wide text-gray-400">Gold answer</p>
            <p className="mt-1 whitespace-pre-wrap text-sm text-gray-600">
              {item?.gold_answer || '—'}
            </p>
          </div>
        </div>
      </Section>

      <Section
        title="Contexts"
        description={
          trace?.retrieved_contexts?.length
            ? '检索上下文（按 rank 排序）。quote 校验以这些文本为准。'
            : '本次 Trace 没有落库上下文；无法展示或复核 quote 来源。'
        }
      >
        {trace?.retrieved_contexts?.length ? (
          <ol className="space-y-3">
            {trace.retrieved_contexts.map((context, index) => (
              <li
                key={`${context.chunk_id || context.document_id || index}`}
                className="rounded border border-gray-100 bg-gray-50 p-3"
              >
                <div className="flex flex-wrap items-center gap-2 text-[11px] text-gray-500">
                  <Badge size="sm">C{context.rank ?? index + 1}</Badge>
                  {context.title ? <span>{context.title}</span> : null}
                  {typeof context.score === 'number' ? (
                    <span>score {formatScore(context.score, 3)}</span>
                  ) : null}
                  {context.chunk_id ? (
                    <span className="font-mono">chunk {shortId(context.chunk_id)}</span>
                  ) : null}
                </div>
                <p className="mt-2 whitespace-pre-wrap text-sm text-gray-800">{context.content}</p>
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-sm text-gray-500">—</p>
        )}
      </Section>

      <Section
        title="指标结果"
        description="每个指标单独保留 status；invalid 或 skipped 不计入均值，悬停图标可查看计算口径。"
      >
        <div className="grid gap-3 sm:grid-cols-3">
          {results.map(row => {
            const meta = resultStatusMeta(row.status)
            const info = metricMeta(row.metric_name)
            const layer = metricLayerMeta(info.layer)
            return (
              <div key={row.id} className="rounded border border-gray-100 bg-gray-50 p-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge variant={layer.variant} size="sm">
                        {layer.label}
                      </Badge>
                      <p className="text-xs font-semibold text-gray-900">{info.zhName}</p>
                      <MetricTooltip metricName={row.metric_name}>
                        <span
                          tabIndex={0}
                          aria-label={`${info.zhName}指标说明`}
                          className="inline-flex cursor-help items-center text-gray-400 hover:text-gray-600 focus:outline-none"
                        >
                          <LuInfo className="h-3.5 w-3.5" aria-hidden="true" />
                        </span>
                      </MetricTooltip>
                    </div>
                    <p className="mt-0.5 font-mono text-[10px] text-gray-400">
                      {info.short} · {info.enName}
                    </p>
                  </div>
                  <Badge variant={meta.variant} size="sm">
                    {meta.label}
                  </Badge>
                </div>
                {info.summary ? (
                  <p className="mt-1 text-[11px] text-gray-500">{info.summary}</p>
                ) : null}
                <p className="mt-2 text-2xl font-bold text-gray-900">{formatScore(row.score, 3)}</p>
                {row.status !== 'evaluated' ? (
                  <p className="mt-1 text-[11px] text-warning-700">
                    {invalidReasonLabel(row.invalid_reason || row.error_message)}
                  </p>
                ) : null}
                <p className="mt-1 font-mono text-[10px] text-gray-400">
                  {row.metric_version} · {row.latency_ms ?? '—'}ms
                </p>
              </div>
            )
          })}
        </div>
      </Section>

      <Section
        title="Claims / Evidence"
        description="Faithfulness 的 claim 明细；quote 必须与 Contexts 连续匹配（supported = 有上下文支撑 · unsupported = 无依据或矛盾 · insufficient = 证据不足）。"
      >
        {claims.length === 0 ? (
          <p className="text-sm text-gray-500">
            没有可展示的 claims（可能是 skipped / invalid，或该指标未返回明细）。
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead>
                <tr className="border-b border-gray-200 text-[11px] uppercase tracking-wide text-gray-400">
                  <th className="py-2 pr-3">ID</th>
                  <th className="py-2 pr-3">类型</th>
                  <th className="py-2 pr-3">支持状态</th>
                  <th className="py-2 pr-3">Claim</th>
                  <th className="py-2">Evidence quotes</th>
                </tr>
              </thead>
              <tbody>
                {claims.map((claim, index) => {
                  const support = claimSupportMeta(claim.support_status)
                  const quotes = quotesOf(claim)
                  return (
                    <tr
                      key={claim.claim_id || index}
                      className="border-b border-gray-100 align-top"
                    >
                      <td className="py-2 pr-3 font-mono text-[11px] text-gray-500">
                        {claim.claim_id || `cl${index + 1}`}
                      </td>
                      <td className="py-2 pr-3 text-xs text-gray-600">
                        {claim.claim_type || '—'}
                        <br />
                        <span className="text-[11px] text-gray-400">
                          {claim.claim_subtype || '—'}
                        </span>
                      </td>
                      <td className="py-2 pr-3">
                        <Badge variant={support.variant} size="sm">
                          {support.label}
                        </Badge>
                        {claim.is_contradictory ? (
                          <p className="mt-1 text-[11px] text-error-700">contradictory</p>
                        ) : null}
                      </td>
                      <td className="max-w-md py-2 pr-3 text-xs text-gray-800">
                        {claim.claim || '—'}
                      </td>
                      <td className="py-2 text-xs text-gray-600">
                        {quotes.length ? (
                          <ul className="space-y-1">
                            {quotes.map((quote, quoteIndex) => (
                              <li
                                key={`${claim.claim_id}-${quoteIndex}`}
                                className="rounded bg-gray-50 px-2 py-1 text-[11px]"
                              >
                                “{quote}”
                              </li>
                            ))}
                          </ul>
                        ) : (
                          <span className="text-gray-400">—</span>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      {hasInvalid ? (
        <Section title="已知限制" description="本 Case 至少一个指标未通过 Judge 契约。">
          <ul className="space-y-2 text-sm">
            {issueRows.map(row => (
              <li key={row.id}>
                <span className="font-medium text-gray-900">{metricLabel(row.metric_name)}</span>
                <span className="ml-2 text-xs text-warning-700">
                  {invalidReasonLabel(row.invalid_reason || row.error_message)}
                </span>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      <Section
        title="人工复核与 Badcase 归因"
        description="支持人工覆写评测判定与定位根因；属于知识库缺口（kb_gap）的 Badcase 可一键写入知识盲区台账。"
      >
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={caseVerdictMeta(verdict).variant} size="sm">
              {caseVerdictMeta(verdict).label}
            </Badge>
            {existingReview?.root_cause ? (
              <Badge variant="default" size="sm">
                当前归因：{rootCauseLabel(existingReview.root_cause)}
              </Badge>
            ) : null}
            {existingReview?.symptom_tag ? (
              <Badge variant="warning" size="sm">
                表型症状：{symptomTagLabel(existingReview.symptom_tag)}
              </Badge>
            ) : null}
            {existingReview?.promoted_gap_id ? (
              <Badge variant="info" size="sm">
                已关联知识库缺口 {shortId(existingReview.promoted_gap_id)}
              </Badge>
            ) : null}
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <span className="mb-1 block text-xs font-medium text-gray-700">复核判定</span>
              <Select
                options={VERDICT_OPTIONS}
                value={verdict}
                onChange={setVerdict}
                disabled={!canWrite}
                ariaLabel="复核判定"
              />
            </div>
            <div>
              <span className="mb-1 block text-xs font-medium text-gray-700">Badcase 根因</span>
              <Select
                options={ROOT_CAUSE_SELECT_OPTIONS}
                value={rootCause}
                onChange={setRootCause}
                disabled={!canWrite}
                ariaLabel="Badcase 根因"
              />
            </div>
            <div>
              <span className="mb-1 block text-xs font-medium text-gray-700">黑盒表型症状</span>
              <Select
                options={SYMPTOM_TAG_SELECT_OPTIONS}
                value={symptomTag}
                onChange={setSymptomTag}
                disabled={!canWrite}
                ariaLabel="黑盒表型症状"
              />
            </div>
            <div>
              <label
                className="mb-1 block text-xs font-medium text-gray-700"
                htmlFor="case-human-score"
              >
                人工复核分（0–1，可选）
              </label>
              <Input
                id="case-human-score"
                type="number"
                step="0.05"
                value={humanScore}
                onChange={setHumanScore}
                disabled={!canWrite}
                placeholder="例如 0.90"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="case-note">
              复核备注
            </label>
            <textarea
              id="case-note"
              rows={2}
              value={note}
              onChange={event => setNote(event.target.value)}
              disabled={!canWrite}
              placeholder="记录排查结论、缺失知识条目或优化建议..."
              className="w-full rounded border border-gray-300 bg-white px-2.5 py-2 text-xs text-gray-800 focus:border-primary-500 focus:outline-none focus:ring-2 focus:ring-primary-500/20 disabled:bg-gray-50"
            />
          </div>

          {canWrite ? (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-gray-100 pt-3">
              <Button size="sm" loading={upsertReviewMutation.isPending} onClick={handleSaveReview}>
                保存复核
              </Button>
              <div className="flex flex-wrap items-center gap-2">
                <div className="w-40">
                  <Select
                    options={PRIORITY_OPTIONS}
                    value={gapPriority}
                    onChange={setGapPriority}
                    ariaLabel="知识库缺口优先级"
                  />
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  loading={promoteGapMutation.isPending}
                  onClick={handlePromoteGap}
                >
                  {existingReview?.promoted_gap_id ? '更新知识库缺口' : '一键转知识库缺口'}
                </Button>
              </div>
            </div>
          ) : null}

          {reviewNotice ? (
            <p role="status" className="text-xs text-success-700">
              {reviewNotice}
            </p>
          ) : null}
          {reviewError ? (
            <p role="alert" className="text-xs text-error-700">
              {reviewError}
            </p>
          ) : null}
        </div>
      </Section>

      {faithfulness?.raw_output ? (
        <Section title="Raw output" description="Judge 原始输出（截断标记见 raw_truncated）。">
          <details>
            <summary className="cursor-pointer text-xs text-gray-500">
              展开原始输出{faithfulness.raw_truncated ? '（已截断）' : ''}
            </summary>
            <pre className="mt-2 max-h-96 overflow-auto whitespace-pre-wrap rounded bg-gray-900 p-3 text-[11px] text-gray-100">
              {faithfulness.raw_output}
            </pre>
          </details>
        </Section>
      ) : null}

      <p className="text-[11px] text-gray-400">
        结果生成于 {formatDateTime(results[0]?.created_at)}；Judge beta，人工复核可覆盖。
      </p>
    </section>
  )
}
