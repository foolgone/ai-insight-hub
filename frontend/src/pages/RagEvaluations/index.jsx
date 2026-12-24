import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  LuArrowLeftRight,
  LuBookOpen,
  LuInfo,
  LuMoreHorizontal,
  LuPlay,
  LuPlus,
  LuRefreshCw,
  LuRotateCcw,
  LuSquare,
  LuUpload,
} from 'react-icons/lu'
import * as Popover from '@radix-ui/react-popover'
import { AsyncState } from '../../components/common/AsyncState'
import { PageHeader } from '../../components/common/PageHeader'
import { Badge } from '../../components/Badge'
import { Button } from '../../components/Button'
import { Empty } from '../../components/Empty'
import { Pagination } from '../../components/Pagination'
import { Popconfirm } from '../../components/Popconfirm'
import { Select } from '../../components/Select'
import { Table } from '../../components/Table'
import { Tabs } from '../../components/Tabs'
import { Tooltip } from '../../components/Tooltip'
import { ByoTraceImportModal } from '../../components/rag/ByoTraceImportModal'
import { CreateRagEvaluationModal } from '../../components/rag/CreateRagEvaluationModal'
import { ExternalTargetsPanel } from '../../components/rag/ExternalTargetsPanel'
import { MetricGuideDrawer } from '../../components/rag/MetricGuideDrawer'
import { MetricTooltip } from '../../components/rag/MetricHint'
import { RagBetaNotice } from '../../components/rag/RagBetaNotice'
import { RagCalibrationCard } from '../../components/rag/RagCalibrationCard'
import { RagMetricsTrendCard } from '../../components/rag/RagMetricsTrendCard'
import { usePermissions } from '../../hooks/usePermissions'
import { useQaDatasetsQuery } from '../../hooks/useQaDatasets'
import {
  useCancelRagEvaluation,
  useRagEvaluationCalibrationQuery,
  useRagEvaluationTrendsQuery,
  useRagEvaluationsQuery,
  useRetryRagEvaluation,
} from '../../hooks/useRagEvaluations'
import { getErrorMessage } from '../../lib/errorMessages'
import { formatDateTime } from '../../lib/format'
import {
  canCancelRun,
  canRetryRun,
  formatScore,
  judgeMetricRows,
  metricMean,
  metricMeta,
  retrievalMetricRows,
  runStatusMeta,
  shortId,
} from '../../lib/ragEvaluation'

const PAGE_SIZE = 10

const STATUS_OPTIONS = [
  { label: '全部状态', value: '' },
  { label: '排队中', value: 'queued' },
  { label: '运行中', value: 'running' },
  { label: '已完成', value: 'completed' },
  { label: '部分失败', value: 'partial_failed' },
  { label: '失败', value: 'failed' },
  { label: '已取消', value: 'cancelled' },
]

const MODE_OPTIONS = [
  { label: '全部模式', value: '' },
  { label: '问答 + Judge (query)', value: 'query' },
  { label: '仅检索 (retrieve)', value: 'retrieve' },
]

export default function RagEvaluations() {
  const { canWrite } = usePermissions()
  const [searchParams, setSearchParams] = useSearchParams()
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState('')
  const [datasetFilter, setDatasetFilter] = useState('')
  const [modeFilter, setModeFilter] = useState('')
  const [trendDatasetId, setTrendDatasetId] = useState('')
  const [includeSubsetRuns, setIncludeSubsetRuns] = useState(false)
  const [calMetricName, setCalMetricName] = useState('')
  const [calDays, setCalDays] = useState(30)
  const [activeTab, setActiveTab] = useState(() =>
    searchParams.get('tab') === 'targets' ? 'targets' : 'runs'
  )
  const [createOpen, setCreateOpen] = useState(false)
  const [byoOpen, setByoOpen] = useState(false)
  const [guideOpen, setGuideOpen] = useState(false)
  const [moreOpen, setMoreOpen] = useState(false)
  const [notice, setNotice] = useState('')
  const [noticeRunId, setNoticeRunId] = useState('')
  const [actionError, setActionError] = useState('')
  const [pendingRunId, setPendingRunId] = useState('')
  const initialDatasetId = searchParams.get('dataset_id') || ''
  const initialVersionId = searchParams.get('dataset_version_id') || ''
  const retryMutation = useRetryRagEvaluation()
  const cancelMutation = useCancelRagEvaluation()

  const datasetsQuery = useQaDatasetsQuery({ page: 1, limit: 100 })
  const datasetsList = useMemo(() => datasetsQuery.data?.items || [], [datasetsQuery.data])
  const datasetOptions = useMemo(
    () => [
      { label: '全部数据集', value: '' },
      ...datasetsList.map(d => ({ label: d.name, value: d.id })),
    ],
    [datasetsList]
  )

  const activeTrendDatasetId = datasetFilter || trendDatasetId || datasetsList[0]?.id || ''
  const trendsQuery = useRagEvaluationTrendsQuery(
    {
      dataset_id: activeTrendDatasetId,
      include_subset_runs: includeSubsetRuns,
      limit: 20,
    },
    { enabled: Boolean(activeTrendDatasetId) }
  )
  const calibrationQuery = useRagEvaluationCalibrationQuery({
    ...(datasetFilter ? { dataset_id: datasetFilter } : {}),
    ...(calMetricName ? { metric_name: calMetricName } : {}),
    days: calDays,
  })

  useEffect(() => {
    if (searchParams.get('action') === 'create') setCreateOpen(true)
  }, [searchParams])

  const closeCreate = () => {
    setCreateOpen(false)
    if (searchParams.get('action')) {
      const next = new URLSearchParams(searchParams)
      next.delete('action')
      next.delete('dataset_id')
      next.delete('dataset_version_id')
      setSearchParams(next, { replace: true })
    }
  }

  const params = useMemo(
    () => ({
      page,
      limit: PAGE_SIZE,
      ...(status ? { status } : {}),
      ...(datasetFilter ? { dataset_id: datasetFilter } : {}),
      ...(modeFilter ? { execution_mode: modeFilter } : {}),
    }),
    [page, status, datasetFilter, modeFilter]
  )
  const query = useRagEvaluationsQuery(params)
  const items = query.data?.items || []
  const pagination = query.data?.pagination

  const handleRetry = async runId => {
    setActionError('')
    setNotice('')
    setNoticeRunId('')
    setPendingRunId(runId)
    try {
      const created = await retryMutation.mutateAsync(runId)
      setNotice(`已创建重试 Run ${shortId(created?.run_id)}，任务已入队。`)
      setNoticeRunId(created?.run_id || '')
    } catch (err) {
      setActionError(getErrorMessage(err))
    } finally {
      setPendingRunId('')
    }
  }

  const handleCancel = async runId => {
    setActionError('')
    setNotice('')
    setNoticeRunId('')
    setPendingRunId(runId)
    try {
      await cancelMutation.mutateAsync(runId)
      setNotice(`评测 Run ${shortId(runId)} 已取消。`)
    } catch (err) {
      setActionError(getErrorMessage(err))
    } finally {
      setPendingRunId('')
    }
  }

  const columns = [
    {
      key: 'status',
      title: '状态',
      dataIndex: 'status',
      render: value => {
        const meta = runStatusMeta(value)
        return (
          <div className="flex flex-col gap-1">
            <Badge variant={meta.variant} size="sm">
              {meta.label}
            </Badge>
            <span className="text-[11px] text-gray-400">{value}</span>
          </div>
        )
      },
    },
    {
      key: 'dataset',
      title: '数据集 / 模式',
      dataIndex: 'dataset_name',
      render: (value, record) => (
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <p className="truncate font-medium text-gray-900">{value || '—'}</p>
            {record.selection_mode === 'badcase_rerun' ? (
              <Badge variant="info" size="sm">
                Badcase 回归
              </Badge>
            ) : null}
          </div>
          <p className="mt-0.5 text-[11px] text-gray-500">
            {record.execution_mode} · {record.adapter} · 版本 {shortId(record.dataset_version_id)}
          </p>
        </div>
      ),
    },
    {
      key: 'items',
      title: '样本',
      dataIndex: 'total_items',
      render: (value, record) => (
        <div className="space-y-1 text-xs">
          <p className="text-gray-700">
            已评分 <span className="font-medium">{record.evaluated_items}</span> /{' '}
            {record.total_items}
          </p>
          <div className="flex flex-wrap gap-1">
            {record.invalid_items > 0 ? (
              <Badge variant="warning" size="sm">
                invalid {record.invalid_items}
              </Badge>
            ) : null}
            {record.failed_items > 0 ? (
              <Badge variant="error" size="sm">
                failed {record.failed_items}
              </Badge>
            ) : null}
            {record.invalid_items === 0 && record.failed_items === 0 ? (
              <span className="text-[11px] text-gray-400">无 invalid / failed</span>
            ) : null}
          </div>
        </div>
      ),
    },
    {
      key: 'metrics',
      title: (
        <Tooltip
          content="query 模式显示忠实度(F)/正确性(C)/相关性(R)；仅检索(retrieve)模式显示命中率(HIT)/首位排名(MRR)/召回(CR)，分值 0–1（越高越好）"
          contentClassName="max-w-[270px] leading-relaxed"
        >
          <span tabIndex={0} className="inline-flex cursor-help items-center gap-1">
            <span>核心指标（忠实 / 正确 / 相关）</span>
            <LuInfo className="h-3.5 w-3.5 text-gray-400" aria-hidden="true" />
          </span>
        </Tooltip>
      ),
      render: (_, record) => {
        const isRetrieveOnly = record.execution_mode === 'retrieve'
        const rows = isRetrieveOnly
          ? (() => {
              const present = retrievalMetricRows(record.aggregate)
              if (present.length > 0) return present.slice(0, 3)
              return ['hit_rate', 'mrr', 'context_recall'].map(name => {
                const meta = metricMeta(name)
                return {
                  name,
                  short: meta.short,
                  zhShort: meta.zhShort,
                  mean: metricMean(record.aggregate, name),
                }
              })
            })()
          : judgeMetricRows(record.aggregate)
        return (
          <div className="flex gap-3 text-xs">
            {rows.map(row => (
              <MetricTooltip key={row.name} metricName={row.name}>
                <div tabIndex={0} className="cursor-help rounded px-0.5 hover:bg-gray-50">
                  <p className="font-mono text-[10px] uppercase tracking-wide text-gray-500">
                    {row.short} <span className="font-sans text-gray-400">{row.zhShort}</span>
                  </p>
                  <p className="font-medium text-gray-900">{formatScore(row.mean, 2)}</p>
                </div>
              </MetricTooltip>
            ))}
          </div>
        )
      },
    },
    {
      key: 'time',
      title: '时间',
      dataIndex: 'created_at',
      render: (value, record) => (
        <div className="text-xs text-gray-600">
          <p>创建 {formatDateTime(value)}</p>
          <p className="text-[11px] text-gray-400">
            {record.completed_at ? `完成 ${formatDateTime(record.completed_at)}` : '—'}
          </p>
        </div>
      ),
    },
    {
      key: 'actions',
      title: '操作',
      render: (_, record) => {
        const busy = pendingRunId === record.id
        return (
          <div className="flex flex-wrap items-center gap-2">
            <Link
              to={`/rag-evaluations/${record.id}`}
              className="text-sm text-primary-600 hover:text-primary-700"
            >
              查看详情
            </Link>
            {canWrite && canCancelRun(record) ? (
              <Popconfirm
                title="确认取消该评测 Run？"
                description="取消后将停止尚未完成的样本，已落库的结果会保留。"
                okText="确认取消"
                onConfirm={() => handleCancel(record.id)}
              >
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  icon={<LuSquare className="h-3.5 w-3.5" />}
                >
                  取消
                </Button>
              </Popconfirm>
            ) : null}
            {canWrite && canRetryRun(record) ? (
              <Popconfirm
                title="重试失败样本？"
                description="将沿用原配置快照新建一次 Run，仅重跑失败样本并保留当前历史记录。"
                okText="确认重试"
                onConfirm={() => handleRetry(record.id)}
              >
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  icon={<LuRotateCcw className="h-3.5 w-3.5" />}
                >
                  重试
                </Button>
              </Popconfirm>
            ) : null}
          </div>
        )
      },
    },
  ]

  return (
    <section className="space-y-6">
      <PageHeader
        index="07"
        eyebrow="RAG Evaluation"
        title="RAG 评测"
        description="管理评测任务、核心指标趋势与异常用例，支持与人工复核联动。"
        actions={
          <>
            <Button
              variant="outline"
              icon={<LuBookOpen className="h-4 w-4" />}
              onClick={() => setGuideOpen(true)}
            >
              指标说明
            </Button>
            <Link
              to="/rag-evaluations/compare"
              className="inline-flex h-10 items-center gap-2 rounded border border-gray-300 bg-white px-4 text-sm text-gray-700 transition-colors hover:bg-gray-50 whitespace-nowrap"
            >
              <LuArrowLeftRight className="h-4 w-4" aria-hidden="true" />
              对比 Run
            </Link>
            <Link
              to="/rag-evaluations/playground"
              className="inline-flex h-10 items-center gap-2 rounded border border-gray-300 bg-white px-4 text-sm text-gray-700 transition-colors hover:bg-gray-50 whitespace-nowrap"
            >
              <LuPlay className="h-4 w-4" aria-hidden="true" />
              单题调试
            </Link>
            <Popover.Root open={moreOpen} onOpenChange={setMoreOpen}>
              <Popover.Trigger asChild>
                <Button
                  variant="outline"
                  aria-label="更多操作"
                  icon={<LuMoreHorizontal className="h-4 w-4" />}
                >
                  更多
                </Button>
              </Popover.Trigger>
              <Popover.Portal>
                <Popover.Content
                  sideOffset={6}
                  align="end"
                  className="z-50 min-w-[168px] rounded-lg border border-gray-200 bg-white p-1.5 shadow-lg focus:outline-none"
                >
                  <button
                    type="button"
                    onClick={() => {
                      setMoreOpen(false)
                      query.refetch()
                    }}
                    className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm text-gray-700 transition-colors hover:bg-gray-50"
                  >
                    <LuRefreshCw className="h-4 w-4 text-gray-500" aria-hidden="true" />
                    <span>刷新</span>
                  </button>
                  {canWrite ? (
                    <button
                      type="button"
                      onClick={() => {
                        setMoreOpen(false)
                        setByoOpen(true)
                      }}
                      className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm text-gray-700 transition-colors hover:bg-gray-50"
                    >
                      <LuUpload className="h-4 w-4 text-gray-500" aria-hidden="true" />
                      <span>导入外部日志</span>
                    </button>
                  ) : null}
                </Popover.Content>
              </Popover.Portal>
            </Popover.Root>
            <Button icon={<LuPlus className="h-4 w-4" />} onClick={() => setCreateOpen(true)}>
              新建评测
            </Button>
          </>
        }
      />

      <RagBetaNotice />

      <Tabs
        items={[
          { key: 'runs', label: '评测任务与趋势' },
          { key: 'targets', label: '被测外部系统' },
        ]}
        value={activeTab}
        onChange={setActiveTab}
      />

      {notice ? (
        <p
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 rounded border border-success-500/30 bg-success-50 p-3 text-sm text-success-700"
        >
          <span>{notice}</span>
          {noticeRunId ? (
            <Link
              to={`/rag-evaluations/${noticeRunId}`}
              className="font-medium text-primary-600 underline hover:text-primary-700"
            >
              查看新 Run
            </Link>
          ) : null}
        </p>
      ) : null}

      {actionError ? (
        <p
          role="alert"
          className="rounded border border-error-500/30 bg-error-50 p-3 text-sm text-error-700"
        >
          {actionError}
        </p>
      ) : null}

      {activeTab === 'targets' ? (
        <ExternalTargetsPanel canWrite={canWrite} />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <div className="w-40">
              <Select
                options={STATUS_OPTIONS}
                value={status}
                placeholder="全部状态"
                onChange={value => {
                  setStatus(value)
                  setPage(1)
                }}
                ariaLabel="按状态筛选"
              />
            </div>
            <div className="w-48">
              <Select
                options={datasetOptions}
                value={datasetFilter}
                placeholder="全部数据集"
                onChange={value => {
                  setDatasetFilter(value)
                  setPage(1)
                }}
                ariaLabel="按数据集筛选"
              />
            </div>
            <div className="w-40">
              <Select
                options={MODE_OPTIONS}
                value={modeFilter}
                placeholder="全部模式"
                onChange={value => {
                  setModeFilter(value)
                  setPage(1)
                }}
                ariaLabel="按评测模式筛选"
              />
            </div>
            {status || datasetFilter || modeFilter ? (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  setStatus('')
                  setDatasetFilter('')
                  setModeFilter('')
                  setPage(1)
                }}
              >
                重置筛选
              </Button>
            ) : null}
            <p className="text-xs text-gray-500">
              共 {pagination?.total ?? 0} 个 Run；运行中的 Run 每 5s 自动刷新。
            </p>
          </div>

          <div className="grid gap-4 xl:grid-cols-12">
            <div className="xl:col-span-7">
              <RagMetricsTrendCard
                runs={items}
                trendsItems={activeTrendDatasetId ? trendsQuery.data?.items || [] : null}
                datasetId={activeTrendDatasetId}
                datasets={datasetsList}
                onSelectDataset={val => setTrendDatasetId(val)}
                includeSubsetRuns={includeSubsetRuns}
                onToggleIncludeSubset={val => setIncludeSubsetRuns(val)}
                loading={Boolean(activeTrendDatasetId) && trendsQuery.isLoading}
                error={trendsQuery.isError ? trendsQuery.error : null}
                onRetry={() => trendsQuery.refetch()}
              />
            </div>
            <div className="xl:col-span-5">
              <RagCalibrationCard
                calibration={calibrationQuery.data}
                loading={calibrationQuery.isLoading}
                error={calibrationQuery.isError ? calibrationQuery.error : null}
                onRetry={() => calibrationQuery.refetch()}
                metricName={calMetricName}
                onChangeMetricName={val => setCalMetricName(val)}
                days={calDays}
                onChangeDays={val => setCalDays(val)}
              />
            </div>
          </div>

          <AsyncState
            loading={query.isLoading}
            error={query.isError ? query.error : null}
            onRetry={() => query.refetch()}
          >
            {items.length === 0 ? (
              <Empty
                title="还没有 RAG 评测 Run"
                description="创建一次评测后，这里会显示状态、指标和 invalid 计数。"
                action={
                  <Button icon={<LuPlus className="h-4 w-4" />} onClick={() => setCreateOpen(true)}>
                    新建评测
                  </Button>
                }
              />
            ) : (
              <Table columns={columns} dataSource={items} rowKey="id" caption="RAG 评测 Run 列表" />
            )}
          </AsyncState>

          {pagination && pagination.total > PAGE_SIZE ? (
            <Pagination
              current={pagination.page}
              pageSize={pagination.limit}
              total={pagination.total}
              onChange={nextPage => setPage(nextPage)}
            />
          ) : null}
        </>
      )}

      <ByoTraceImportModal
        open={byoOpen}
        onClose={() => setByoOpen(false)}
        onImported={res => {
          setActionError('')
          setNotice(
            `已导入外部日志（匹配 ${res?.matched_items ?? 0} 条，模式 ${res?.detected_mode || 'blackbox'}），Run ${shortId(res?.run_id)} 已入队。`
          )
          setNoticeRunId(res?.run_id || '')
          setActiveTab('runs')
          setPage(1)
          query.refetch()
        }}
      />

      <CreateRagEvaluationModal
        key={`${createOpen}-${initialDatasetId}-${initialVersionId}`}
        open={createOpen}
        onClose={closeCreate}
        initialDatasetId={initialDatasetId}
        initialVersionId={initialVersionId}
        onCreated={created => {
          setActionError('')
          setNotice(`已创建 Run ${shortId(created?.run_id)}，任务已入队。`)
          setNoticeRunId(created?.run_id || '')
          setPage(1)
          query.refetch()
          closeCreate()
        }}
      />

      <MetricGuideDrawer open={guideOpen} onClose={() => setGuideOpen(false)} />
    </section>
  )
}
