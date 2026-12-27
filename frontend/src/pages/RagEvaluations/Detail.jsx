import { Suspense, lazy, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  LuArrowLeft,
  LuArrowLeftRight,
  LuBookOpen,
  LuClipboardCheck,
  LuFileText,
  LuFlaskConical,
  LuInfo,
  LuRefreshCw,
  LuRotateCcw,
  LuSparkles,
  LuSquare,
} from 'react-icons/lu'
import { AsyncState } from '../../components/common/AsyncState'
import { PageLoading } from '../../components/common/PageLoading'
import { Badge } from '../../components/Badge'
import { Button } from '../../components/Button'
import { Empty } from '../../components/Empty'
import { Popconfirm } from '../../components/Popconfirm'
import { Select } from '../../components/Select'
import { Table } from '../../components/Table'
import { BadcaseRerunModal } from '../../components/rag/BadcaseRerunModal'
import { EpistemicBoundaryBanner } from '../../components/rag/EpistemicBoundaryBanner'
import { MetricGuideDrawer } from '../../components/rag/MetricGuideDrawer'
import { MetricHeaderLabel, MetricTooltip } from '../../components/rag/MetricHint'
import { ProbeAndAbstentionPanel } from '../../components/rag/ProbeAndAbstentionPanel'
import { RagBetaNotice } from '../../components/rag/RagBetaNotice'
import { RagCaseQuickReviewModal } from '../../components/rag/RagCaseQuickReviewModal'
import { RemediationPlanDrawer } from '../../components/rag/RemediationPlanDrawer'
import { useCopilotConfigQuery } from '../../hooks/useCopilot'

const CopilotDrawer = lazy(() =>
  import('../../components/copilot/CopilotDrawer').then(mod => ({ default: mod.CopilotDrawer }))
)
import { usePermissions } from '../../hooks/usePermissions'
import {
  useCancelRagEvaluation,
  useDatasetItemsQuery,
  useRagCaseReviewsQuery,
  useRagEvaluationFailuresQuery,
  useRagEvaluationQuery,
  useRagEvaluationResultsQuery,
  useRetryRagEvaluation,
  useUpsertRagCaseReview,
} from '../../hooks/useRagEvaluations'
import { getErrorMessage } from '../../lib/errorMessages'
import { formatDateTime } from '../../lib/format'
import {
  canCancelRun,
  canRetryRun,
  caseKnownIssue,
  caseVerdictMeta,
  evaluateCaseGate,
  extractRunTuningParams,
  formatPercent,
  formatScore,
  groupResultsByItem,
  invalidReasonLabel,
  itemDisplayLabel,
  judgeMetricRows,
  metricLabel,
  metricMean,
  metricMeta,
  metricShort,
  resolveRunThresholds,
  resultStatusMeta,
  retrievalMetricRows,
  ROOT_CAUSE_OPTIONS,
  rootCauseLabel,
  runKnownIssues,
  runStatusMeta,
  shortId,
  symptomTagLabel,
} from '../../lib/ragEvaluation'

const GATE_FILTER_OPTIONS = [
  { label: '全部 Case', value: 'all' },
  { label: '仅看 Badcase（未达门禁）', value: 'badcase' },
  { label: '仅看达标 Case', value: 'passed' },
]

const VERDICT_FILTER_OPTIONS = [
  { label: '全部复核状态', value: 'all' },
  { label: '待复核', value: 'pending' },
  { label: '确认 Badcase', value: 'fail' },
  { label: '人工通过', value: 'pass' },
]

const ROOT_CAUSE_FILTER_OPTIONS = [{ label: '全部归因标签', value: 'all' }, ...ROOT_CAUSE_OPTIONS]

function MetricCard({ row, threshold }) {
  const meta = metricMeta(row.name)
  const hasThreshold = typeof threshold === 'number' && Number.isFinite(threshold)
  const metThreshold = hasThreshold && row.mean !== null ? row.mean >= threshold : null
  return (
    <div className="rounded-md border border-gray-200 bg-white p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <h3 className="text-sm font-semibold text-gray-900">{meta.zhName}</h3>
            <MetricTooltip metricName={row.name}>
              <span
                tabIndex={0}
                aria-label={`${meta.zhName}指标说明`}
                className="inline-flex cursor-help items-center text-gray-400 hover:text-gray-600 focus:outline-none"
              >
                <LuInfo className="h-3.5 w-3.5" aria-hidden="true" />
              </span>
            </MetricTooltip>
          </div>
          <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-gray-400">
            {row.short} · {row.label}
          </p>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-1">
          {metThreshold !== null ? (
            <Badge variant={metThreshold ? 'success' : 'error'} size="sm">
              {metThreshold ? '达标' : '未达标'} ≥ {formatScore(threshold, 2)}
            </Badge>
          ) : null}
          {row.invalid > 0 ? (
            <Badge variant="warning" size="sm">
              invalid {row.invalid}
            </Badge>
          ) : null}
        </div>
      </div>
      {meta.summary ? <p className="mt-1.5 text-xs text-gray-500">{meta.summary}</p> : null}
      <p className="mt-2 text-3xl font-bold text-gray-900">{formatScore(row.mean, 3)}</p>
      <p className="mt-1 text-xs text-gray-500">
        已评分 {row.evaluated} · 覆盖率 {formatPercent(row.coverage)}
        {row.skipped ? ` · 跳过 ${row.skipped}` : ''}
      </p>
      {row.mean === null ? (
        <p className="mt-1 text-[11px] text-gray-400">无有效评分（不伪装成 0）</p>
      ) : null}
    </div>
  )
}

export default function RagEvaluationDetail() {
  const { runId } = useParams()
  const navigate = useNavigate()
  const { canWrite } = usePermissions()
  const { data: copilotConfig } = useCopilotConfigQuery()
  const [copilotOpen, setCopilotOpen] = useState(false)
  const [actionNotice, setActionNotice] = useState('')
  const [retryRunId, setRetryRunId] = useState('')
  const [rerunCompareTargetId, setRerunCompareTargetId] = useState('')
  const [actionError, setActionError] = useState('')
  const [gateFilter, setGateFilter] = useState('all')
  const [verdictFilter, setVerdictFilter] = useState('all')
  const [rootCauseFilter, setRootCauseFilter] = useState('all')
  const [quickReviewOpen, setQuickReviewOpen] = useState(false)
  const [badcaseRerunOpen, setBadcaseRerunOpen] = useState(false)
  const [remediationOpen, setRemediationOpen] = useState(false)
  const [guideOpen, setGuideOpen] = useState(false)
  const runQuery = useRagEvaluationQuery(runId)
  const run = runQuery.data
  const retryMutation = useRetryRagEvaluation()
  const cancelMutation = useCancelRagEvaluation()

  const resultsQuery = useRagEvaluationResultsQuery(runId, { limit: 100 })
  const failuresQuery = useRagEvaluationFailuresQuery(runId, { limit: 100 })
  const reviewsQuery = useRagCaseReviewsQuery(runId)
  const upsertReviewMutation = useUpsertRagCaseReview(runId)
  const itemsQuery = useDatasetItemsQuery(run?.dataset_id, run?.dataset_version_id, {
    enabled: Boolean(run?.dataset_id && run?.dataset_version_id),
  })

  const itemMap = useMemo(() => {
    const map = new Map()
    for (const item of itemsQuery.data?.items || []) map.set(item.id, item)
    return map
  }, [itemsQuery.data])

  const reviewMap = useMemo(() => {
    const map = new Map()
    for (const review of reviewsQuery.data?.items || []) map.set(review.dataset_item_id, review)
    return map
  }, [reviewsQuery.data])

  const thresholds = useMemo(() => resolveRunThresholds(run), [run])

  const cases = useMemo(
    () => groupResultsByItem(resultsQuery.data?.items || []),
    [resultsQuery.data]
  )

  const enrichedCases = useMemo(
    () =>
      cases.map(row => ({
        ...row,
        gate: evaluateCaseGate(row, thresholds),
        review: reviewMap.get(row.itemId) || null,
      })),
    [cases, reviewMap, thresholds]
  )

  const filteredCases = useMemo(
    () =>
      enrichedCases.filter(row => {
        if (gateFilter === 'badcase' && !row.gate.isBadcase) return false
        if (gateFilter === 'passed' && row.gate.passed !== true) return false
        const verdict = row.review?.verdict || 'pending'
        if (verdictFilter !== 'all' && verdict !== verdictFilter) return false
        if (rootCauseFilter !== 'all' && row.review?.root_cause !== rootCauseFilter) return false
        return true
      }),
    [enrichedCases, gateFilter, rootCauseFilter, verdictFilter]
  )

  const quickReviewCases = useMemo(() => {
    if (gateFilter !== 'all' || verdictFilter !== 'all' || rootCauseFilter !== 'all') {
      return filteredCases
    }
    const badcases = enrichedCases.filter(row => row.gate.isBadcase)
    return badcases.length > 0 ? badcases : enrichedCases
  }, [enrichedCases, filteredCases, gateFilter, rootCauseFilter, verdictFilter])

  const gateStats = useMemo(() => {
    const serverGate = run?.aggregate?.gate
    const passedLocal = enrichedCases.filter(row => row.gate.passed === true).length
    const badcaseLocal = enrichedCases.filter(row => row.gate.isBadcase).length
    const evaluatedLocal = passedLocal + badcaseLocal
    const passedCases = serverGate?.passed_cases ?? passedLocal
    const failedCases = serverGate?.failed_cases ?? badcaseLocal
    const evaluatedCases = serverGate?.evaluated_cases ?? evaluatedLocal
    const passRate =
      serverGate?.pass_rate ?? (evaluatedCases > 0 ? passedCases / evaluatedCases : null)
    return {
      passedCases,
      failedCases,
      evaluatedCases,
      passRate,
    }
  }, [enrichedCases, run?.aggregate?.gate])

  const reviewSummary = reviewsQuery.data?.summary || {
    total_reviewed: 0,
    passed: 0,
    failed: 0,
    pending: 0,
    by_root_cause: {},
  }
  const metricRows = judgeMetricRows(run?.aggregate)
  const retrievalRows = retrievalMetricRows(run?.aggregate)
  const tuningParams = extractRunTuningParams(run)
  const issues = runKnownIssues(run)
  const failures = failuresQuery.data?.items || []
  const statusMeta = runStatusMeta(run?.status)

  const isTerminalRun = ['completed', 'partial_failed', 'failed', 'cancelled'].includes(
    run?.status || ''
  )
  const badcaseCount = useMemo(
    () =>
      enrichedCases.filter(
        c => c.review?.verdict === 'fail' || (c.gate?.isBadcase && c.review?.verdict !== 'pass')
      ).length,
    [enrichedCases]
  )

  const handleCancel = async () => {
    setActionError('')
    setActionNotice('')
    setRetryRunId('')
    setRerunCompareTargetId('')
    try {
      await cancelMutation.mutateAsync(run.id)
      setActionNotice(`评测 Run ${shortId(run.id)} 已取消。`)
      runQuery.refetch()
    } catch (err) {
      setActionError(getErrorMessage(err))
    }
  }

  const handleRetry = async () => {
    setActionError('')
    setActionNotice('')
    setRetryRunId('')
    setRerunCompareTargetId('')
    try {
      const created = await retryMutation.mutateAsync(run.id)
      setActionNotice(`已创建重试 Run ${shortId(created?.run_id)}，任务已入队。`)
      setRetryRunId(created?.run_id || '')
    } catch (err) {
      setActionError(getErrorMessage(err))
    }
  }

  if (runQuery.isLoading) return <PageLoading label="正在加载评测 Run..." />
  if (runQuery.isError) {
    return <AsyncState error={runQuery.error} onRetry={() => runQuery.refetch()} />
  }
  if (!run) {
    return (
      <Empty
        title="未找到评测 Run"
        description="该 Run 可能已被删除，或当前账号无权查看。"
        action={
          <Link to="/rag-evaluations" className="text-sm text-primary-600">
            返回 Run 列表
          </Link>
        }
      />
    )
  }

  const caseColumns = [
    {
      key: 'case',
      title: 'Case',
      dataIndex: 'itemId',
      render: (value, record) => {
        const item = itemMap.get(value)
        return (
          <div className="min-w-0">
            <p className="truncate text-sm font-medium text-gray-900">{itemDisplayLabel(item)}</p>
            <p className="mt-0.5 truncate text-[11px] text-gray-500">
              {item?.query || `item ${shortId(value)}`}
            </p>
            <p className="mt-0.5 font-mono text-[10px] text-gray-400">
              {record.traceId ? `trace ${shortId(record.traceId)}` : 'no trace'}
            </p>
          </div>
        )
      },
    },
    ...(run.execution_mode === 'retrieve'
      ? ['hit_rate', 'mrr', 'context_recall']
      : [
          'faithfulness',
          'answer_correctness',
          'answer_relevancy',
          ...(retrievalRows.length > 0 ? ['hit_rate'] : []),
        ]
    ).map(metric => ({
      key: metric,
      title: <MetricHeaderLabel metricName={metric} compact />,
      render: (_, record) => {
        const row = record.metrics[metric]
        if (!row) return <span className="text-xs text-gray-400">—</span>
        const meta = resultStatusMeta(row.status)
        return (
          <div className="space-y-1">
            <Badge variant={meta.variant} size="sm">
              {meta.label}
            </Badge>
            <p className="text-xs text-gray-700">{formatScore(row.score, 2)}</p>
          </div>
        )
      },
    })),
    {
      key: 'gate_review',
      title: '门禁 / 复核',
      render: (_, record) => {
        const verdictMeta = record.review ? caseVerdictMeta(record.review.verdict) : null
        return (
          <div className="space-y-1">
            {record.gate.isBadcase ? (
              <Badge variant="error" size="sm">
                未达门禁
              </Badge>
            ) : record.gate.passed === true ? (
              <Badge variant="success" size="sm">
                达标
              </Badge>
            ) : (
              <Badge variant="default" size="sm">
                待评分
              </Badge>
            )}
            {verdictMeta && record.review.verdict !== 'pending' ? (
              <div className="flex flex-wrap items-center gap-1">
                <Badge variant={verdictMeta.variant} size="sm">
                  {verdictMeta.label}
                </Badge>
                {record.review.root_cause ? (
                  <span className="text-[11px] text-gray-600">
                    {rootCauseLabel(record.review.root_cause)}
                  </span>
                ) : null}
                {record.review.symptom_tag ? (
                  <Badge variant="warning" size="sm">
                    {symptomTagLabel(record.review.symptom_tag)}
                  </Badge>
                ) : null}
                {record.review.promoted_gap_id ? (
                  <Badge variant="info" size="sm">
                    已转缺口
                  </Badge>
                ) : null}
              </div>
            ) : null}
          </div>
        )
      },
    },
    {
      key: 'issue',
      title: 'invalid / 失败原因',
      render: (_, record) => {
        const issue = caseKnownIssue(record)
        if (!issue) return <span className="text-xs text-gray-400">—</span>
        return <span className="text-xs text-warning-700">{invalidReasonLabel(issue)}</span>
      },
    },
    {
      key: 'actions',
      title: '操作',
      render: (_, record) => (
        <div className="flex flex-wrap items-center gap-2.5">
          <Link
            to={`/rag-evaluations/${run.id}/cases/${record.itemId}`}
            className="text-sm text-primary-600 hover:text-primary-700"
          >
            查看 Case
          </Link>
          <Link
            to={`/rag-evaluations/playground?run_id=${run.id}&item_id=${record.itemId}`}
            className="text-xs text-gray-600 hover:text-primary-600"
          >
            调试
          </Link>
        </div>
      ),
    },
  ]

  const failureColumns = [
    {
      key: 'metric',
      title: '指标',
      dataIndex: 'metric_name',
      render: value => {
        const meta = metricMeta(value)
        return (
          <span className="text-xs text-gray-700">
            {meta.zhName}（{meta.enName}）
          </span>
        )
      },
    },
    {
      key: 'status',
      title: '状态',
      dataIndex: 'status',
      render: value => {
        const meta = resultStatusMeta(value)
        return (
          <Badge variant={meta.variant} size="sm">
            {meta.label}
          </Badge>
        )
      },
    },
    {
      key: 'reason',
      title: '原因',
      render: (_, record) => (
        <span className="text-xs text-warning-700">
          {invalidReasonLabel(record.invalid_reason || record.error_message)}
        </span>
      ),
    },
    {
      key: 'case',
      title: '定位',
      render: (_, record) => (
        <Link
          to={`/rag-evaluations/${run.id}/cases/${record.dataset_item_id}`}
          className="text-sm text-primary-600 hover:text-primary-700"
        >
          查看 Case
        </Link>
      ),
    },
  ]

  return (
    <section className="space-y-6">
      <div>
        <Link
          to="/rag-evaluations"
          className="inline-flex items-center gap-1 text-sm text-gray-500 hover:text-gray-700"
        >
          <LuArrowLeft className="h-4 w-4" aria-hidden="true" />
          返回 Run 列表
        </Link>
        <div className="mt-2 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl font-bold text-gray-900 lg:text-3xl">评测 Run 详情</h1>
              <Badge variant={statusMeta.variant}>{statusMeta.label}</Badge>
              {run.aggregate?.judge_cache?.hits > 0 ? (
                <Badge variant="info" size="sm">
                  缓存命中 {run.aggregate.judge_cache.hits}/
                  {run.aggregate.judge_cache.hits + (run.aggregate.judge_cache.misses || 0)}
                </Badge>
              ) : run.config_snapshot?.use_judge_cache === false ? (
                <Badge variant="default" size="sm">
                  已关闭 Judge 缓存
                </Badge>
              ) : null}
            </div>
            <p className="mt-1 text-xs text-gray-500">
              {run.dataset_name} · {run.execution_mode} · {run.adapter} · 版本{' '}
              {shortId(run.dataset_version_id)} · 创建于 {formatDateTime(run.created_at)}
            </p>
            <p className="mt-0.5 font-mono text-[11px] text-gray-400">Run {run.id}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {canWrite && canCancelRun(run) ? (
              <Popconfirm
                title="确认取消该评测 Run？"
                description="取消后将停止尚未完成的样本，已落库的结果会保留。"
                okText="确认取消"
                onConfirm={handleCancel}
              >
                <Button
                  variant="outline"
                  disabled={cancelMutation.isPending}
                  icon={<LuSquare className="h-4 w-4" />}
                >
                  取消评测
                </Button>
              </Popconfirm>
            ) : null}
            {canWrite && canRetryRun(run) ? (
              <Popconfirm
                title="重试失败样本？"
                description="将沿用原配置快照新建一次 Run，仅重跑失败样本并保留当前历史记录。"
                okText="确认重试"
                onConfirm={handleRetry}
              >
                <Button
                  variant="outline"
                  disabled={retryMutation.isPending}
                  icon={<LuRotateCcw className="h-4 w-4" />}
                >
                  重试失败样本
                </Button>
              </Popconfirm>
            ) : null}
            <Button
              variant="outline"
              icon={<LuBookOpen className="h-4 w-4" />}
              onClick={() => setGuideOpen(true)}
            >
              指标说明
            </Button>
            <Button
              variant="outline"
              icon={<LuRefreshCw className="h-4 w-4" />}
              onClick={() => {
                runQuery.refetch()
                resultsQuery.refetch()
                failuresQuery.refetch()
                reviewsQuery.refetch()
              }}
            >
              刷新
            </Button>
            <Link
              to={`/rag-evaluations/compare?base=${run.id}`}
              className="inline-flex h-10 items-center gap-2 rounded border border-gray-300 bg-white px-4 text-sm text-gray-700 transition-colors hover:bg-gray-50"
            >
              <LuArrowLeftRight className="h-4 w-4" aria-hidden="true" />
              对比此 Run
            </Link>
            {copilotConfig?.rag_evaluation?.enabled !== false ? (
              <Button
                variant="primary"
                icon={<LuSparkles className="h-4 w-4" />}
                onClick={() => setCopilotOpen(true)}
              >
                AI 调优助手
              </Button>
            ) : null}
            {isTerminalRun ? (
              <Button
                variant="outline"
                icon={<LuClipboardCheck className="h-4 w-4" />}
                onClick={() => setRemediationOpen(true)}
              >
                导出整改清单
              </Button>
            ) : null}
            <Link
              to="/reports"
              className="inline-flex h-10 items-center gap-2 rounded border border-gray-300 bg-white px-4 text-sm text-gray-700 transition-colors hover:bg-gray-50"
            >
              <LuFileText className="h-4 w-4" aria-hidden="true" />
              去报告中心
            </Link>
          </div>
        </div>
      </div>

      <RagBetaNotice issues={issues} />
      <EpistemicBoundaryBanner boundary={run.aggregate?.epistemic_boundary} />

      {actionNotice ? (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 rounded border border-success-500/30 bg-success-50 p-3 text-sm text-success-700"
        >
          <span>{actionNotice}</span>
          <div className="flex flex-wrap items-center gap-3">
            {retryRunId ? (
              <Link
                to={`/rag-evaluations/${retryRunId}`}
                className="font-medium text-primary-600 underline hover:text-primary-700"
              >
                查看新 Run
              </Link>
            ) : null}
            {rerunCompareTargetId ? (
              <Link
                to={`/rag-evaluations/compare?base=${run.id}&target=${rerunCompareTargetId}`}
                className="font-medium text-primary-600 underline hover:text-primary-700"
              >
                对比修复率
              </Link>
            ) : null}
          </div>
        </div>
      ) : null}

      {actionError ? (
        <p
          role="alert"
          className="rounded border border-error-500/30 bg-error-50 p-3 text-sm text-error-700"
        >
          {actionError}
        </p>
      ) : null}

      {run.error_message ? (
        <p
          role="alert"
          className="rounded border border-error-500/30 bg-error-50 p-3 text-sm text-error-700"
        >
          {run.error_message}
        </p>
      ) : null}

      {tuningParams.length > 0 ? (
        <div className="rounded-md border border-gray-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-gray-900">评测参数快照</h2>
          <div className="mt-2.5 flex flex-wrap gap-2">
            {tuningParams.map(param => (
              <span
                key={param.key}
                className="inline-flex items-center gap-1 rounded border border-gray-200 bg-gray-50 px-2.5 py-1 text-xs text-gray-700"
              >
                <span className="text-gray-400">{param.label}:</span>
                <span className="font-mono font-medium text-gray-900">{param.value}</span>
              </span>
            ))}
          </div>
        </div>
      ) : null}

      {retrievalRows.length > 0 ? (
        <div className="space-y-2">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-sm font-semibold text-gray-700">检索层指标</h2>
            <span className="text-[11px] text-gray-500">
              确定性计算 · 0 LLM 费用 · 分值 0–1（越高越好）
            </span>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {retrievalRows.map(row => (
              <MetricCard key={row.name} row={row} threshold={thresholds?.[row.name]} />
            ))}
          </div>
        </div>
      ) : null}

      {run.execution_mode !== 'retrieve' ? (
        <div className="space-y-2">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-sm font-semibold text-gray-700">生成层指标（LLM Judge）</h2>
            <span className="text-[11px] text-gray-500">LLM 语义核查 · 分值 0–1（越高越好）</span>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {metricRows.map(row => (
              <MetricCard key={row.name} row={row} threshold={thresholds?.[row.name]} />
            ))}
            {run.aggregate?.metrics?.assertion_pass ? (
              <MetricCard
                row={{
                  name: 'assertion_pass',
                  label: metricLabel('assertion_pass'),
                  short: metricShort('assertion_pass'),
                  mean: metricMean(run.aggregate, 'assertion_pass'),
                  evaluated: run.aggregate.metrics.assertion_pass.evaluated ?? 0,
                  invalid: run.aggregate.metrics.assertion_pass.invalid ?? 0,
                  failed: run.aggregate.metrics.assertion_pass.failed ?? 0,
                  skipped: run.aggregate.metrics.assertion_pass.skipped ?? 0,
                  coverage: run.aggregate.metrics.assertion_pass.coverage ?? 0,
                }}
                threshold={thresholds?.assertion_pass}
              />
            ) : null}
          </div>
        </div>
      ) : null}

      <ProbeAndAbstentionPanel aggregate={run.aggregate} />

      <div className="rounded-md border border-gray-200 bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-gray-900">验收门禁与 Badcase 归因</h2>
            <p className="mt-0.5 text-xs text-gray-500">
              门禁通过率 {formatPercent(gateStats.passRate)} · 达标 {gateStats.passedCases} 条 ·
              未达门禁 {gateStats.failedCases} 条 · 已人工复核 {reviewSummary.total_reviewed} 条
              （确认 Badcase {reviewSummary.failed} / 人工通过 {reviewSummary.passed}）
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {canWrite && isTerminalRun ? (
              <Button
                size="sm"
                variant="outline"
                disabled={badcaseCount === 0}
                icon={<LuFlaskConical className="h-4 w-4" />}
                onClick={() => setBadcaseRerunOpen(true)}
              >
                Badcase 专项回归
              </Button>
            ) : null}
            <Button
              size="sm"
              variant="outline"
              disabled={quickReviewCases.length === 0}
              icon={<LuClipboardCheck className="h-4 w-4" />}
              onClick={() => setQuickReviewOpen(true)}
            >
              Badcase 连续快筛
            </Button>
          </div>
        </div>
        {Object.keys(reviewSummary.by_root_cause || {}).length > 0 ||
        Object.keys(reviewSummary.by_symptom_tag || {}).length > 0 ? (
          <div className="mt-3 flex flex-wrap gap-2">
            {Object.entries(reviewSummary.by_root_cause || {}).map(([cause, count]) => (
              <span
                key={`cause-${cause}`}
                className="inline-flex items-center gap-1 rounded-full border border-gray-200 bg-gray-50 px-2.5 py-0.5 text-xs text-gray-700"
              >
                <span>{rootCauseLabel(cause)}</span>
                <span className="font-mono font-semibold text-gray-900">{count}</span>
              </span>
            ))}
            {Object.entries(reviewSummary.by_symptom_tag || {}).map(([tag, count]) => (
              <Badge key={`sym-${tag}`} variant="warning" size="sm">
                {symptomTagLabel(tag)} · {count}
              </Badge>
            ))}
          </div>
        ) : null}
      </div>

      <div className="rounded-md border border-gray-200 bg-white p-4">
        <h2 className="text-sm font-semibold text-gray-900">样本进度</h2>
        <div className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4 lg:grid-cols-7">
          {[
            ['总数', run.total_items],
            ['已评分', run.evaluated_items],
            ['invalid', run.invalid_items],
            ['失败', run.failed_items],
            ['跳过', run.skipped_items],
            ['未处理', run.unprocessed_items],
            ['完成任务', run.completed_items],
          ].map(([label, value]) => (
            <div key={label} className="rounded border border-gray-100 bg-gray-50 px-3 py-2">
              <p className="text-[11px] text-gray-500">{label}</p>
              <p className="text-lg font-semibold text-gray-900">{value}</p>
            </div>
          ))}
        </div>
      </div>

      <div className="rounded-md border border-gray-200 bg-white p-4">
        <h2 className="text-sm font-semibold text-gray-900">Known issues</h2>
        {issues.length === 0 ? (
          <p className="mt-2 text-sm text-gray-500">
            本 Run 没有 invalid / failed / skipped / unprocessed。
          </p>
        ) : (
          <ul className="mt-3 space-y-2">
            {issues.map(issue => (
              <li key={issue.key} className="flex flex-col gap-1 text-sm">
                <div className="flex items-center gap-2">
                  <Badge variant="warning" size="sm">
                    {issue.label}
                  </Badge>
                  <span className="font-medium text-gray-900">{issue.count}</span>
                </div>
                <p className="text-xs text-gray-500">{issue.hint}</p>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-gray-900">Case 列表</h2>
            <p className="text-xs text-gray-500">
              最多展示最近 100 条结果；悬停指标列头可查看计算口径与默认阈值，逐条保留 status 与
              invalid 原因。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="w-44">
              <Select
                options={GATE_FILTER_OPTIONS}
                value={gateFilter}
                onChange={setGateFilter}
                ariaLabel="按门禁筛选 Case"
              />
            </div>
            <div className="w-36">
              <Select
                options={VERDICT_FILTER_OPTIONS}
                value={verdictFilter}
                onChange={setVerdictFilter}
                ariaLabel="按复核状态筛选 Case"
              />
            </div>
            <div className="w-44">
              <Select
                options={ROOT_CAUSE_FILTER_OPTIONS}
                value={rootCauseFilter}
                onChange={setRootCauseFilter}
                ariaLabel="按归因筛选 Case"
              />
            </div>
          </div>
        </div>
        <AsyncState
          loading={resultsQuery.isLoading}
          error={resultsQuery.isError ? resultsQuery.error : null}
          onRetry={() => resultsQuery.refetch()}
        >
          {filteredCases.length === 0 ? (
            <Empty
              title={cases.length === 0 ? '还没有 Case 结果' : '当前筛选下没有匹配的 Case'}
              description={
                cases.length === 0
                  ? run.status === 'running' || run.status === 'queued'
                    ? '评测仍在运行，稍后会逐步出现结果。'
                    : '本次 Run 没有产生可展示的结果。'
                  : '请调整门禁或人工复核筛选条件。'
              }
            />
          ) : (
            <Table
              columns={caseColumns}
              dataSource={filteredCases}
              rowKey="itemId"
              caption="RAG 评测 Case 列表"
            />
          )}
        </AsyncState>
      </div>

      <div>
        <h2 className="mb-2 text-lg font-semibold text-gray-900">失败与 invalid</h2>
        <AsyncState
          loading={failuresQuery.isLoading}
          error={failuresQuery.isError ? failuresQuery.error : null}
          onRetry={() => failuresQuery.refetch()}
        >
          {failures.length === 0 ? (
            <p className="rounded-md border border-dashed border-gray-300 bg-white p-6 text-sm text-gray-500">
              没有 failed 结果。
            </p>
          ) : (
            <Table
              columns={failureColumns}
              dataSource={failures}
              rowKey="id"
              caption="失败与 invalid 结果"
            />
          )}
        </AsyncState>
      </div>

      <RagCaseQuickReviewModal
        open={quickReviewOpen}
        onClose={() => setQuickReviewOpen(false)}
        runId={run.id}
        cases={quickReviewCases}
        itemMap={itemMap}
        reviewMap={reviewMap}
        thresholds={thresholds}
        canWrite={canWrite}
        submitting={upsertReviewMutation.isPending}
        onSubmitReview={async (itemId, payload) => {
          await upsertReviewMutation.mutateAsync({ itemId, payload })
        }}
      />

      <BadcaseRerunModal
        open={badcaseRerunOpen}
        onClose={() => setBadcaseRerunOpen(false)}
        run={run}
        enrichedCases={enrichedCases}
        onCreated={created => {
          setBadcaseRerunOpen(false)
          setActionError('')
          setActionNotice(`已创建 Badcase 专项回归 Run ${shortId(created?.run_id)}，任务已入队。`)
          setRetryRunId(created?.run_id || '')
          setRerunCompareTargetId(created?.run_id || '')
        }}
      />

      <RemediationPlanDrawer
        open={remediationOpen}
        onClose={() => setRemediationOpen(false)}
        runId={run.id}
        datasetName={run.dataset_name}
      />

      <MetricGuideDrawer open={guideOpen} onClose={() => setGuideOpen(false)} />

      {copilotOpen ? (
        <Suspense fallback={null}>
          <CopilotDrawer
            open={copilotOpen}
            onClose={() => setCopilotOpen(false)}
            scopeType="rag_run"
            scopeId={run.id}
            title="RAG 评测调优助手"
            onCitationClick={cit => {
              if (cit?.kind === 'rag_case' && cit?.id) {
                setCopilotOpen(false)
                navigate(`/rag-evaluations/${cit.meta?.run_id || run.id}/cases/${cit.id}`)
              }
            }}
          />
        </Suspense>
      ) : null}
    </section>
  )
}
