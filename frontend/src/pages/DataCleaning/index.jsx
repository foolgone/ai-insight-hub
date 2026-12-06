import { useCallback, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { format } from 'date-fns'
import { LuDownload, LuPlus, LuRefreshCw } from 'react-icons/lu'
import { Badge } from '../../components/Badge'
import { PageHeader } from '../../components/common/PageHeader'
import { Button } from '../../components/Button'
import { Checkbox } from '../../components/Checkbox'
import { DatePicker } from '../../components/DatePicker'
import { Empty } from '../../components/Empty'
import { Input } from '../../components/Input'
import { Pagination } from '../../components/Pagination'
import { Progress } from '../../components/Progress'
import { Select } from '../../components/Select'
import { Table } from '../../components/Table'
import { Tabs } from '../../components/Tabs'
import { AgentStatusBadge } from '../../components/business/AgentStatusBadge'
import { CleanedDataDrawer } from '../../components/cleaning/CleanedDataDrawer'
import { CreateCleaningModal } from '../../components/cleaning/CreateCleaningModal'
import { RawDataPanel } from '../../components/cleaning/RawDataPanel'
import {
  cleanedDataKeys,
  useBatchReviewCleanedData,
  useCleanedDataQuery,
  useReviewCleanedData,
} from '../../hooks/useCleaning'
import { useClearStaleDatasource } from '../../hooks/useClearStaleDatasource'
import { useTaskStream } from '../../hooks/useTaskStream'
import { useCancelTask, useRetryTask, useTasksQuery } from '../../hooks/useTasks'
import { useDatasourceStore } from '../../stores/datasourceStore'
import { downloadTextFile, toCsv } from '../../lib/download'
import { getErrorMessage } from '../../lib/errorMessages'
import { pollIntervalWithRateLimit } from '../../lib/polling'
import { formatDateTime } from '../../lib/format'
import { notify } from '../../lib/toast'

const TASK_TABS = [
  { key: 'all', label: '全部' },
  { key: 'running', label: '进行中' },
  { key: 'completed', label: '已完成' },
  { key: 'failed', label: '失败' },
  { key: 'cancelled', label: '已取消' },
]

const TASK_TYPE_LABELS = {
  clean: '清洗',
  structure: '转写切分',
  evaluate: '评估',
  extract: '提取',
  analyze: '洞察',
  report: '报告',
}

const TASK_STEP_LABELS = {
  queued: '排队中',
  pending: '等待中',
  running: '处理中',
  processing: '处理中',
  cleaning: '清洗中',
  deduplicating: '去重中',
  normalizing: '标准化中',
  scoring: '质量评分中',
  evaluating: '评估中',
  extracting: '提取中',
  completed: '已完成',
  failed: '已失败',
  cancelled: '已取消',
}

const TASK_PAGE_SIZE = 20
const RESULT_PAGE_SIZE = 10

const REVIEW_STATUS_FILTER_OPTIONS = [
  { value: '', label: '全部审核状态' },
  { value: 'pending', label: '待复核' },
  { value: 'approved', label: '已通过' },
  { value: 'discarded', label: '已丢弃' },
]

const REVIEW_STATUS_BADGE = {
  pending: { label: '待复核', variant: 'default' },
  approved: { label: '已通过', variant: 'success' },
  discarded: { label: '已丢弃', variant: 'error' },
}

function TruncatedCell({ text }) {
  return (
    <span className="block max-w-[260px] truncate" title={text}>
      {text}
    </span>
  )
}

export default function DataCleaning() {
  const currentDatasourceId = useDatasourceStore(state => state.currentId)

  const [activeStatus, setActiveStatus] = useState('all')
  const [taskPage, setTaskPage] = useState(1)
  const [createOpen, setCreateOpen] = useState(false)
  const [selectedResult, setSelectedResult] = useState(null)

  const [resultPage, setResultPage] = useState(1)
  const [minScore, setMinScore] = useState('')
  const [maxScore, setMaxScore] = useState('')
  const [onlyIssues, setOnlyIssues] = useState(false)
  const [reviewStatus, setReviewStatus] = useState('')
  const [dateRange, setDateRange] = useState({ start: '', end: '' })
  const [selectedRowKeys, setSelectedRowKeys] = useState([])

  const cancelMutation = useCancelTask()
  const retryMutation = useRetryTask()
  const reviewMutation = useReviewCleanedData()
  const batchReviewMutation = useBatchReviewCleanedData()
  const queryClient = useQueryClient()
  const seenCompleted = useRef(new Set())
  const handleTasks = useCallback(
    payload => {
      const fresh = (payload?.items || []).filter(
        task =>
          task.task_type === 'clean' &&
          task.status === 'completed' &&
          !seenCompleted.current.has(task.id)
      )
      if (fresh.length === 0) return
      fresh.forEach(task => seenCompleted.current.add(task.id))
      queryClient.invalidateQueries({ queryKey: cleanedDataKeys.all })
    },
    [queryClient]
  )
  // T11：优先用 SSE 推送；连接不可用时回退到 3s 轮询
  const { connected: streamConnected } = useTaskStream(Boolean(currentDatasourceId), {
    onTasks: handleTasks,
  })

  const taskParams = useMemo(
    () => ({
      task_type: 'clean',
      page: taskPage,
      limit: TASK_PAGE_SIZE,
      sort: '-created_at',
      ...(activeStatus === 'all' ? {} : { status: activeStatus }),
    }),
    [activeStatus, taskPage]
  )

  const tasksQuery = useTasksQuery(taskParams, {
    refetchInterval: query => {
      if (streamConnected) return false
      return pollIntervalWithRateLimit(3000, query, data =>
        (data?.items || []).some(task => task.status === 'pending' || task.status === 'running')
      )
    },
  })

  const resultParams = useMemo(
    () => ({
      page: resultPage,
      limit: RESULT_PAGE_SIZE,
      ...(minScore ? { quality_score_min: Number(minScore) } : {}),
      ...(maxScore ? { quality_score_max: Number(maxScore) } : {}),
      ...(onlyIssues ? { has_issues: true } : {}),
      ...(reviewStatus ? { review_status: reviewStatus } : {}),
      ...(dateRange.start ? { date_from: dateRange.start } : {}),
      ...(dateRange.end ? { date_to: `${dateRange.end}T23:59:59` } : {}),
    }),
    [resultPage, minScore, maxScore, onlyIssues, reviewStatus, dateRange]
  )

  const cleanedQuery = useCleanedDataQuery(currentDatasourceId, resultParams)
  useClearStaleDatasource(cleanedQuery.error, currentDatasourceId)

  const handleReviewSave = async payload => {
    if (!currentDatasourceId || !selectedResult?.id) return
    try {
      const updated = await reviewMutation.mutateAsync({
        datasourceId: currentDatasourceId,
        dataId: selectedResult.id,
        payload,
      })
      setSelectedResult(updated)
      notify.success('复核结果已保存')
    } catch (error) {
      notify.error(getErrorMessage(error))
    }
  }

  const handleBatchReview = async nextStatus => {
    if (!currentDatasourceId || selectedRowKeys.length === 0) return
    try {
      const result = await batchReviewMutation.mutateAsync({
        datasourceId: currentDatasourceId,
        payload: {
          ids: selectedRowKeys,
          review_status: nextStatus,
        },
      })
      setSelectedRowKeys([])
      const label = nextStatus === 'approved' ? '通过' : '丢弃'
      notify.success(`已批量${label} ${result?.updated_count ?? selectedRowKeys.length} 条记录`)
    } catch (error) {
      notify.error(getErrorMessage(error))
    }
  }

  const handleCancel = async task => {
    try {
      await cancelMutation.mutateAsync(task.id)
      notify.success('任务已取消')
    } catch (error) {
      notify.error(getErrorMessage(error))
    }
  }

  const handleRetry = async task => {
    try {
      await retryMutation.mutateAsync(task.id)
      notify.success('任务已重新入队')
    } catch (error) {
      notify.error(getErrorMessage(error))
    }
  }

  const taskColumns = [
    {
      key: 'id',
      title: '任务 ID',
      render: (_, task) => <span className="font-mono text-xs">{String(task.id).slice(0, 8)}</span>,
    },
    {
      key: 'type',
      title: '类型',
      dataIndex: 'task_type',
      render: value => TASK_TYPE_LABELS[value] || value,
    },
    {
      key: 'status',
      title: '状态',
      dataIndex: 'status',
      render: value => <AgentStatusBadge status={value} />,
    },
    {
      key: 'progress',
      title: '进度',
      dataIndex: 'progress',
      render: value => <Progress percent={value || 0} showPercent />,
    },
    {
      key: 'current_step',
      title: '阶段',
      dataIndex: 'current_step',
      render: value =>
        value ? (
          <span className="whitespace-nowrap text-xs text-gray-600">
            {TASK_STEP_LABELS[value] || value}
          </span>
        ) : (
          '—'
        ),
    },
    {
      key: 'created_at',
      title: '创建时间',
      dataIndex: 'created_at',
      render: value => formatDateTime(value),
    },
    {
      key: 'actions',
      title: '操作',
      render: (_, task) => {
        if (task.status === 'pending' || task.status === 'running') {
          return (
            <Button
              size="sm"
              variant="outline"
              loading={cancelMutation.isPending && cancelMutation.variables === task.id}
              onClick={() => handleCancel(task)}
            >
              取消
            </Button>
          )
        }
        if (task.status === 'failed') {
          return (
            <Button
              size="sm"
              variant="outline"
              loading={retryMutation.isPending && retryMutation.variables === task.id}
              onClick={() => handleRetry(task)}
            >
              重试
            </Button>
          )
        }
        if (task.status === 'completed') {
          return (
            <a href="#cleaned-results" className="text-sm text-primary-600 hover:text-primary-700">
              查看结果
            </a>
          )
        }
        return <span className="text-xs text-gray-400">—</span>
      },
    },
  ]

  const resultColumns = [
    {
      key: 'timestamp',
      title: '时间',
      dataIndex: 'timestamp',
      render: value => formatDateTime(value),
    },
    {
      key: 'user_message',
      title: '用户消息',
      dataIndex: 'user_message',
      render: value => <TruncatedCell text={value} />,
    },
    {
      key: 'ai_response',
      title: 'AI 回复',
      dataIndex: 'ai_response',
      render: value => <TruncatedCell text={value} />,
    },
    {
      key: 'quality_score',
      title: '质量分',
      dataIndex: 'quality_score',
      render: value => Number(value ?? 0).toFixed(1),
    },
    {
      key: 'issues',
      title: '问题',
      dataIndex: 'issues',
      render: issues =>
        Array.isArray(issues) && issues.length > 0 ? (
          <Badge variant="warning" size="sm">
            {issues.length}
          </Badge>
        ) : (
          '—'
        ),
    },
    {
      key: 'review_status',
      title: '审核状态',
      dataIndex: 'review_status',
      render: status => {
        const meta = REVIEW_STATUS_BADGE[status] || REVIEW_STATUS_BADGE.pending
        return (
          <Badge variant={meta.variant} size="sm">
            {meta.label}
          </Badge>
        )
      },
    },
    {
      key: 'actions',
      title: '操作',
      render: (_, item) => (
        <Button size="sm" variant="ghost" onClick={() => setSelectedResult(item)}>
          查看
        </Button>
      ),
    },
  ]

  const tasks = tasksQuery.data?.items || []
  const taskPagination = tasksQuery.data?.pagination
  const cleanedItems = cleanedQuery.data?.items || []
  const cleanedPagination = cleanedQuery.data?.pagination

  return (
    <section className="space-y-6">
      <PageHeader
        index="03"
        eyebrow="Cleaning"
        title="数据清洗"
        description="清洗任务异步执行，进行中的任务每 3 秒自动刷新进度。"
        actions={
          <>
            <Button
              variant="outline"
              icon={<LuRefreshCw className="h-4 w-4" />}
              onClick={() => tasksQuery.refetch()}
            >
              刷新
            </Button>
            <Button
              icon={<LuPlus className="h-4 w-4" />}
              onClick={() => setCreateOpen(true)}
              disabled={!currentDatasourceId}
            >
              新建清洗任务
            </Button>
          </>
        }
      />

      <div className="rounded-md border border-gray-200 bg-white p-4">
        {!currentDatasourceId ? (
          <Empty
            title="尚未选择数据源"
            description="先创建或选择一个数据源，再新建清洗任务。"
            action={
              <div className="flex flex-wrap items-center justify-center gap-2">
                <Link
                  to="/data-sources?action=create"
                  className="inline-flex h-8 items-center rounded border border-gray-300 px-3 text-xs text-gray-700 hover:bg-gray-50"
                >
                  新建数据源
                </Link>
                <Link
                  to="/data-sources"
                  className="inline-flex h-8 items-center rounded border border-gray-300 px-3 text-xs text-gray-700 hover:bg-gray-50"
                >
                  去数据源管理
                </Link>
              </div>
            }
          />
        ) : (
          <>
            <Tabs
              items={TASK_TABS}
              value={activeStatus}
              onChange={value => {
                setActiveStatus(value)
                setTaskPage(1)
              }}
            />

            <div className="mt-4">
              <Table
                columns={taskColumns}
                dataSource={tasks}
                loading={tasksQuery.isLoading}
                emptyText={
                  activeStatus === 'all' ? '暂无清洗任务，先新建一个吧' : '当前状态下暂无任务'
                }
                caption="清洗任务列表"
              />

              {tasksQuery.isError ? (
                <div className="mt-3 flex items-center justify-between rounded border border-error-200 bg-error-50 px-3 py-2 text-sm text-error-700">
                  任务列表加载失败：{getErrorMessage(tasksQuery.error)}
                  <Button size="sm" variant="outline" onClick={() => tasksQuery.refetch()}>
                    重试
                  </Button>
                </div>
              ) : null}

              {taskPagination && taskPagination.total > 0 ? (
                <Pagination
                  current={taskPage}
                  pageSize={TASK_PAGE_SIZE}
                  total={taskPagination.total}
                  onChange={page => setTaskPage(page)}
                  className="mt-3"
                />
              ) : null}
            </div>
          </>
        )}
      </div>

      <RawDataPanel datasourceId={currentDatasourceId} />

      {currentDatasourceId ? (
        <div id="cleaned-results" className="rounded-md border border-gray-200 bg-white p-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-lg font-semibold text-gray-900">清洗结果</h2>
              <p className="mt-0.5 text-xs text-gray-500">
                按当前数据源（Header 选择器）查询，可按质量分/问题/日期筛选。
              </p>
            </div>
            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                icon={<LuDownload className="h-4 w-4" />}
                onClick={() => {
                  const rows = [
                    ['时间', '用户消息', 'AI回复', '质量分', '问题数', '审核状态'],
                    ...cleanedItems.map(item => [
                      formatDateTime(item.timestamp),
                      item.user_message || '',
                      item.ai_response || '',
                      Number(item.quality_score ?? 0).toFixed(1),
                      Array.isArray(item.issues) ? item.issues.length : 0,
                      (REVIEW_STATUS_BADGE[item.review_status] || REVIEW_STATUS_BADGE.pending)
                        .label,
                    ]),
                  ]
                  downloadTextFile(
                    `cleaned-data-${format(new Date(), 'yyyyMMdd')}.csv`,
                    toCsv(rows)
                  )
                }}
                disabled={cleanedItems.length === 0}
              >
                导出 CSV
              </Button>
              <Button
                variant="outline"
                icon={<LuRefreshCw className="h-4 w-4" />}
                onClick={() => cleanedQuery.refetch()}
              >
                刷新结果
              </Button>
            </div>
          </div>

          {!currentDatasourceId ? (
            <div className="mt-4">
              <Empty
                title="尚未选择数据源"
                description="在顶部「数据源选择器」中选择一个数据源后查看清洗结果。"
                action={
                  <Link
                    to="/data-sources"
                    className="inline-flex h-8 items-center rounded border border-gray-300 px-3 text-xs text-gray-700 hover:bg-gray-50"
                  >
                    去数据源管理
                  </Link>
                }
              />
            </div>
          ) : (
            <>
              <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
                <Input
                  type="number"
                  value={minScore}
                  onChange={value => {
                    setMinScore(value)
                    setResultPage(1)
                    setSelectedRowKeys([])
                  }}
                  placeholder="最低质量分（0–100）"
                  aria-label="最低质量分"
                />
                <Input
                  type="number"
                  value={maxScore}
                  onChange={value => {
                    setMaxScore(value)
                    setResultPage(1)
                    setSelectedRowKeys([])
                  }}
                  placeholder="最高质量分（如 60）"
                  aria-label="最高质量分"
                />
                <Select
                  ariaLabel="审核状态筛选"
                  options={REVIEW_STATUS_FILTER_OPTIONS}
                  value={reviewStatus}
                  onChange={value => {
                    setReviewStatus(value)
                    setResultPage(1)
                    setSelectedRowKeys([])
                  }}
                />
                <div className="flex items-center">
                  <Checkbox
                    label="仅看有问题"
                    checked={onlyIssues}
                    onCheckedChange={checked => {
                      setOnlyIssues(checked === true)
                      setResultPage(1)
                      setSelectedRowKeys([])
                    }}
                  />
                </div>
                <div className="sm:col-span-2">
                  <DatePicker
                    value={dateRange}
                    onChange={value => {
                      setDateRange(value)
                      setResultPage(1)
                      setSelectedRowKeys([])
                    }}
                  />
                </div>
              </div>

              {selectedRowKeys.length > 0 ? (
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-primary-200 bg-primary-50/60 px-3.5 py-2 text-xs text-primary-900">
                  <span>
                    已选择 <strong className="font-mono">{selectedRowKeys.length}</strong>{' '}
                    条清洗记录
                  </span>
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      loading={batchReviewMutation.isPending}
                      onClick={() => handleBatchReview('approved')}
                    >
                      批量通过
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={batchReviewMutation.isPending}
                      onClick={() => handleBatchReview('discarded')}
                    >
                      批量丢弃
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={batchReviewMutation.isPending}
                      onClick={() => setSelectedRowKeys([])}
                    >
                      取消选择
                    </Button>
                  </div>
                </div>
              ) : null}

              <div className="mt-4">
                <Table
                  columns={resultColumns}
                  dataSource={cleanedItems}
                  rowKey={record => record.id || record.dialogue_id}
                  rowSelection={{
                    selectedRowKeys,
                    onChange: setSelectedRowKeys,
                  }}
                  loading={cleanedQuery.isLoading}
                  emptyText="当前筛选条件下暂无清洗结果"
                  caption="清洗结果列表"
                />

                {cleanedQuery.isError ? (
                  <div className="mt-3 flex items-center justify-between rounded border border-error-200 bg-error-50 px-3 py-2 text-sm text-error-700">
                    清洗结果加载失败：{getErrorMessage(cleanedQuery.error)}
                    <Button size="sm" variant="outline" onClick={() => cleanedQuery.refetch()}>
                      重试
                    </Button>
                  </div>
                ) : null}

                {cleanedPagination && cleanedPagination.total > 0 ? (
                  <Pagination
                    current={resultPage}
                    pageSize={RESULT_PAGE_SIZE}
                    total={cleanedPagination.total}
                    onChange={page => setResultPage(page)}
                    className="mt-3"
                  />
                ) : null}
              </div>
            </>
          )}
        </div>
      ) : null}

      <CreateCleaningModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        defaultDatasourceId={currentDatasourceId}
      />
      <CleanedDataDrawer
        item={selectedResult}
        open={Boolean(selectedResult)}
        onClose={() => setSelectedResult(null)}
        onReviewSave={handleReviewSave}
        saving={reviewMutation.isPending}
      />
    </section>
  )
}
