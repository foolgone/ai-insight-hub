import { useCallback, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { LuArrowRight, LuFilter, LuPlus, LuRefreshCw } from 'react-icons/lu'
import { PageHeader } from '../../components/common/PageHeader'
import { Button } from '../../components/Button'
import { Empty } from '../../components/Empty'
import { Pagination } from '../../components/Pagination'
import { Progress } from '../../components/Progress'
import { Table } from '../../components/Table'
import { Tabs } from '../../components/Tabs'
import { AgentStatusBadge } from '../../components/business/AgentStatusBadge'
import { CreateCleaningModal } from '../../components/cleaning/CreateCleaningModal'
import { RawDataPanel } from '../../components/cleaning/RawDataPanel'
import { cleanedDataKeys, useCleanedDataReviewSummaryQuery } from '../../hooks/useCleaning'
import { useClearStaleDatasource } from '../../hooks/useClearStaleDatasource'
import { useTaskStream } from '../../hooks/useTaskStream'
import { useCancelTask, useRetryTask, useTasksQuery } from '../../hooks/useTasks'
import { useDatasourceStore } from '../../stores/datasourceStore'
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

export default function DataCleaning() {
  const currentDatasourceId = useDatasourceStore(state => state.currentId)

  const [activeStatus, setActiveStatus] = useState('all')
  const [taskPage, setTaskPage] = useState(1)
  const [createOpen, setCreateOpen] = useState(false)

  const cancelMutation = useCancelTask()
  const retryMutation = useRetryTask()
  const queryClient = useQueryClient()
  const seenCompleted = useRef(new Set())

  const handleTasks = useCallback(
    payload => {
      const fresh = (payload?.items || []).filter(
        task =>
          (task.task_type === 'clean' || task.task_type === 'structure') &&
          task.status === 'completed' &&
          !seenCompleted.current.has(task.id)
      )
      if (fresh.length === 0) return
      fresh.forEach(task => seenCompleted.current.add(task.id))
      queryClient.invalidateQueries({ queryKey: cleanedDataKeys.all })
    },
    [queryClient]
  )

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

  const reviewSummaryQuery = useCleanedDataReviewSummaryQuery(currentDatasourceId)
  useClearStaleDatasource(tasksQuery.error || reviewSummaryQuery.error, currentDatasourceId)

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
            <Link
              to="/data-cleaning/review"
              className="text-sm text-primary-600 hover:text-primary-700"
            >
              查看结果
            </Link>
          )
        }
        return <span className="text-xs text-gray-400">—</span>
      },
    },
  ]

  const tasks = tasksQuery.data?.items || []
  const taskPagination = tasksQuery.data?.pagination
  const reviewSummary = reviewSummaryQuery.data || null

  return (
    <section className="space-y-6">
      <PageHeader
        index="03"
        eyebrow="Cleaning"
        title="数据清洗"
        description="清洗任务异步执行，进行中的任务每 3 秒自动刷新进度；完成后可在「清洗结果与人工筛选」页按原始顺序复核。"
        actions={
          <>
            <Button
              variant="outline"
              icon={<LuRefreshCw className="h-4 w-4" />}
              onClick={() => tasksQuery.refetch()}
            >
              刷新
            </Button>
            {currentDatasourceId ? (
              <Link
                to="/data-cleaning/review"
                className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-3.5 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50"
              >
                <LuFilter className="h-4 w-4" />
                <span>清洗结果筛选</span>
              </Link>
            ) : null}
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

      {currentDatasourceId && reviewSummary && reviewSummary.total > 0 ? (
        <div className="flex flex-col gap-3 rounded-md border border-gray-200 bg-white px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between">
          <div className="text-sm text-gray-700">
            <span className="font-medium text-gray-900">人工筛选进度：</span>共{' '}
            <strong className="font-mono">{reviewSummary.total}</strong> 条 · 待复核{' '}
            <strong className="font-mono text-gray-900">{reviewSummary.pending}</strong> · 已通过{' '}
            <strong className="font-mono text-success-700">{reviewSummary.approved}</strong> ·
            已丢弃 <strong className="font-mono text-error-700">{reviewSummary.discarded}</strong>
          </div>
          <Link
            to="/data-cleaning/review"
            className="inline-flex items-center gap-1 text-sm font-medium text-primary-600 hover:text-primary-700"
          >
            <span>前往清洗结果与人工筛选</span>
            <LuArrowRight className="h-4 w-4" />
          </Link>
        </div>
      ) : null}

      <CreateCleaningModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        defaultDatasourceId={currentDatasourceId}
      />
    </section>
  )
}
