import { useCallback, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { format } from 'date-fns'
import { LuCheck, LuDownload, LuRefreshCw, LuSparkles, LuX, LuZap } from 'react-icons/lu'
import { Badge } from '../../components/Badge'
import { PageHeader } from '../../components/common/PageHeader'
import { Button } from '../../components/Button'
import { Checkbox } from '../../components/Checkbox'
import { DatePicker } from '../../components/DatePicker'
import { Empty } from '../../components/Empty'
import { Input } from '../../components/Input'
import { Pagination } from '../../components/Pagination'
import { Popconfirm } from '../../components/Popconfirm'
import { Progress } from '../../components/Progress'
import { Select } from '../../components/Select'
import { Table } from '../../components/Table'
import { CleanedDataDrawer } from '../../components/cleaning/CleanedDataDrawer'
import { QuickTriageModal } from '../../components/cleaning/QuickTriageModal'
import { CopilotDrawer } from '../../components/copilot/CopilotDrawer'
import { getCleanedData } from '../../api/cleaning'
import { useCopilotConfigQuery } from '../../hooks/useCopilot'
import {
  cleanedDataKeys,
  useBatchReviewCleanedData,
  useBatchReviewCleanedDataByFilter,
  useCleanedDataQuery,
  useCleanedDataReviewSummaryQuery,
  useReviewCleanedData,
} from '../../hooks/useCleaning'
import { useClearStaleDatasource } from '../../hooks/useClearStaleDatasource'
import { useTaskStream } from '../../hooks/useTaskStream'
import { useDatasourceStore } from '../../stores/datasourceStore'
import { downloadTextFile, toCsv } from '../../lib/download'
import { getErrorMessage } from '../../lib/errorMessages'
import { formatDateTime } from '../../lib/format'
import { notify } from '../../lib/toast'

const PAGE_SIZE_OPTIONS = [
  { value: '10', label: '10 条/页' },
  { value: '20', label: '20 条/页' },
  { value: '50', label: '50 条/页' },
  { value: '100', label: '100 条/页' },
]

const SORT_OPTIONS = [
  { value: 'source_order', label: '按原序（对话/转写/文本）' },
  { value: 'timestamp', label: '按时间正序' },
  { value: '-timestamp', label: '按时间倒序' },
  { value: 'quality_score', label: '质量分从低到高' },
  { value: '-quality_score', label: '质量分从高到低' },
]

const ISSUE_FILTER_OPTIONS = [
  { value: '', label: '全部问题类型' },
  { value: 'duplicate', label: '疑似重复' },
  { value: 'pii_redacted', label: '已自动脱敏' },
  { value: 'empty_ai_response', label: 'AI 回复为空' },
  { value: 'empty_user_message', label: '用户消息为空' },
  { value: 'structure_unparsed', label: '未切分问答' },
  { value: 'mono_speaker_unknown', label: '单声道说话人未知' },
]

const TRIAGE_ZONE_LABELS = {
  green: '绿区 · 建议通过',
  gray: '灰区 · 重点复核',
  red: '红区 · 建议丢弃',
}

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

function getSourceBadge(item) {
  const source = item?.metadata?.source
  if (source === 'rule_parser') return { label: '对话', variant: 'info' }
  if (source === 'asr' || source === 'asr_structured') return { label: '转写', variant: 'warning' }
  return { label: '文本', variant: 'default' }
}

function TruncatedCell({ text }) {
  return (
    <span className="block max-w-[260px] truncate" title={text}>
      {text}
    </span>
  )
}

export default function CleanedReview() {
  const currentDatasourceId = useDatasourceStore(state => state.currentId)

  const [selectedResult, setSelectedResult] = useState(null)
  const [copilotOpen, setCopilotOpen] = useState(false)
  const { data: copilotConfig } = useCopilotConfigQuery()

  const [resultPage, setResultPage] = useState(1)
  const [resultPageSize, setResultPageSize] = useState(20)
  const [sortBy, setSortBy] = useState('source_order')
  const [minScore, setMinScore] = useState('')
  const [maxScore, setMaxScore] = useState('')
  const [onlyIssues, setOnlyIssues] = useState(false)
  const [issueFilter, setIssueFilter] = useState('')
  const [searchKeyword, setSearchKeyword] = useState('')
  const [triageZone, setTriageZone] = useState('')
  const [reviewStatus, setReviewStatus] = useState('')
  const [dateRange, setDateRange] = useState({ start: '', end: '' })
  const [selectedRowKeys, setSelectedRowKeys] = useState([])
  const [quickTriageOpen, setQuickTriageOpen] = useState(false)
  const [quickTriageItems, setQuickTriageItems] = useState([])

  const reviewMutation = useReviewCleanedData()
  const batchReviewMutation = useBatchReviewCleanedData()
  const batchReviewByFilterMutation = useBatchReviewCleanedDataByFilter()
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

  useTaskStream(Boolean(currentDatasourceId), {
    onTasks: handleTasks,
  })

  const resultParams = useMemo(
    () => ({
      page: resultPage,
      limit: resultPageSize,
      sort: sortBy,
      ...(minScore ? { quality_score_min: Number(minScore) } : {}),
      ...(maxScore ? { quality_score_max: Number(maxScore) } : {}),
      ...(onlyIssues ? { has_issues: true } : {}),
      ...(issueFilter ? { issue: issueFilter } : {}),
      ...(searchKeyword.trim() ? { search: searchKeyword.trim() } : {}),
      ...(triageZone ? { triage_zone: triageZone } : {}),
      ...(reviewStatus ? { review_status: reviewStatus } : {}),
      ...(dateRange.start ? { date_from: dateRange.start } : {}),
      ...(dateRange.end ? { date_to: `${dateRange.end}T23:59:59` } : {}),
    }),
    [
      resultPage,
      resultPageSize,
      sortBy,
      minScore,
      maxScore,
      onlyIssues,
      issueFilter,
      searchKeyword,
      triageZone,
      reviewStatus,
      dateRange,
    ]
  )

  const hasActiveFilter = Boolean(
    triageZone ||
    searchKeyword.trim() ||
    issueFilter ||
    reviewStatus ||
    minScore ||
    maxScore ||
    onlyIssues ||
    dateRange.start ||
    dateRange.end
  )

  const cleanedQuery = useCleanedDataQuery(currentDatasourceId, resultParams)
  const reviewSummaryQuery = useCleanedDataReviewSummaryQuery(currentDatasourceId)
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

  const handleQuickRowDecision = async (item, nextStatus) => {
    if (!currentDatasourceId || !item?.id) return
    try {
      await reviewMutation.mutateAsync({
        datasourceId: currentDatasourceId,
        dataId: item.id,
        payload: { review_status: nextStatus },
      })
      notify.success(nextStatus === 'approved' ? '已标记通过' : '已丢弃脏数据')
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

  const handleBatchReviewByFilter = async (nextStatus, overrides = {}) => {
    if (!currentDatasourceId) return
    try {
      const payload = {
        review_status: nextStatus,
        ...(minScore ? { quality_score_min: Number(minScore) } : {}),
        ...(maxScore ? { quality_score_max: Number(maxScore) } : {}),
        ...(onlyIssues ? { has_issues: true } : {}),
        ...(issueFilter ? { issue: issueFilter } : {}),
        ...(searchKeyword.trim() ? { search: searchKeyword.trim() } : {}),
        ...(triageZone ? { triage_zone: triageZone } : {}),
        ...(reviewStatus ? { current_review_status: reviewStatus } : {}),
        ...(dateRange.start ? { date_from: dateRange.start } : {}),
        ...(dateRange.end ? { date_to: `${dateRange.end}T23:59:59` } : {}),
        ...overrides,
      }
      const result = await batchReviewByFilterMutation.mutateAsync({
        datasourceId: currentDatasourceId,
        payload,
      })
      setSelectedRowKeys([])
      const label = nextStatus === 'approved' ? '通过' : '丢弃'
      notify.success(`已按条件批量${label} ${result?.updated_count ?? 0} 条记录`)
    } catch (error) {
      notify.error(getErrorMessage(error))
    }
  }

  const resultColumns = [
    {
      key: 'source_order',
      title: '序号',
      dataIndex: 'source_order',
      render: (value, item) => {
        const localIdx = cleanedItems.indexOf(item)
        const seq = value ?? (resultPage - 1) * resultPageSize + (localIdx >= 0 ? localIdx : 0) + 1
        const badge = getSourceBadge(item)
        return (
          <div className="flex items-center gap-1.5 whitespace-nowrap">
            <span className="font-mono text-xs text-gray-600">#{seq}</span>
            <Badge variant={badge.variant} size="sm">
              {badge.label}
            </Badge>
          </div>
        )
      },
    },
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
      title: '快捷操作',
      render: (_, item) => (
        <div className="flex items-center gap-1 whitespace-nowrap">
          {item.id ? (
            <>
              <Button
                size="sm"
                variant="ghost"
                disabled={reviewMutation.isPending || item.review_status === 'approved'}
                onClick={() => handleQuickRowDecision(item, 'approved')}
                title="标记通过"
              >
                <LuCheck className="h-3.5 w-3.5 text-success-600" />
                <span className="sr-only">通过</span>
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={reviewMutation.isPending || item.review_status === 'discarded'}
                onClick={() => handleQuickRowDecision(item, 'discarded')}
                title="丢弃脏数据"
              >
                <LuX className="h-3.5 w-3.5 text-error-600" />
                <span className="sr-only">丢弃</span>
              </Button>
            </>
          ) : null}
          <Button size="sm" variant="ghost" onClick={() => setSelectedResult(item)}>
            查看
          </Button>
        </div>
      ),
    },
  ]

  const cleanedItems = cleanedQuery.data?.items || []
  const cleanedPagination = cleanedQuery.data?.pagination
  const reviewSummary = reviewSummaryQuery.data || null
  const reviewedPercent =
    reviewSummary && reviewSummary.total > 0
      ? Math.round(((reviewSummary.approved + reviewSummary.discarded) / reviewSummary.total) * 100)
      : 0

  const openQuickTriage = () => {
    const pendingInPage = cleanedItems.filter(
      item => (item.review_status || 'pending') === 'pending'
    )
    setQuickTriageItems(pendingInPage.length > 0 ? pendingInPage : cleanedItems)
    setQuickTriageOpen(true)
  }

  return (
    <section className="space-y-6">
      <PageHeader
        index="03B"
        eyebrow="Cleaning Review"
        title="清洗结果与人工筛选"
        description="默认按原始顺序（对话顺序 → 录音转写顺序 → 文本顺序）排列，支持三区分流、批量处理、连续快筛与 AI 助手。"
        actions={
          <>
            <Button
              icon={<LuZap className="h-4 w-4" />}
              onClick={openQuickTriage}
              disabled={!currentDatasourceId || cleanedItems.length === 0}
            >
              进入连续快筛
            </Button>
            {currentDatasourceId && copilotConfig?.cleaning?.enabled !== false ? (
              <Button
                variant="outline"
                icon={<LuSparkles className="h-4 w-4" />}
                onClick={() => setCopilotOpen(true)}
              >
                AI 数据助手
              </Button>
            ) : null}
            <Button
              variant="outline"
              icon={<LuDownload className="h-4 w-4" />}
              onClick={() => {
                const rows = [
                  ['序号', '来源', '时间', '用户消息', 'AI回复', '质量分', '问题数', '审核状态'],
                  ...cleanedItems.map((item, idx) => [
                    item.source_order ?? (resultPage - 1) * resultPageSize + idx + 1,
                    getSourceBadge(item).label,
                    formatDateTime(item.timestamp),
                    item.user_message || '',
                    item.ai_response || '',
                    Number(item.quality_score ?? 0).toFixed(1),
                    Array.isArray(item.issues) ? item.issues.length : 0,
                    (REVIEW_STATUS_BADGE[item.review_status] || REVIEW_STATUS_BADGE.pending).label,
                  ]),
                ]
                downloadTextFile(
                  `cleaned-data-${format(new Date(), 'yyyyMMdd')}.csv`,
                  toCsv(rows)
                )
              }}
              disabled={!currentDatasourceId || cleanedItems.length === 0}
            >
              导出 CSV
            </Button>
            <Button
              variant="outline"
              icon={<LuRefreshCw className="h-4 w-4" />}
              onClick={() => cleanedQuery.refetch()}
              disabled={!currentDatasourceId}
            >
              刷新结果
            </Button>
          </>
        }
      />

      <div id="cleaned-results" className="rounded-md border border-gray-200 bg-white p-4">
        {!currentDatasourceId ? (
          <Empty
            title="尚未选择数据源"
            description="在顶部「数据源选择器」中选择一个数据源后查看清洗结果并人工筛选。"
            action={
              <div className="flex flex-wrap items-center justify-center gap-2">
                <Link
                  to="/data-sources"
                  className="inline-flex h-8 items-center rounded border border-gray-300 px-3 text-xs text-gray-700 hover:bg-gray-50"
                >
                  去数据源管理
                </Link>
                <Link
                  to="/data-cleaning"
                  className="inline-flex h-8 items-center rounded border border-gray-300 px-3 text-xs text-gray-700 hover:bg-gray-50"
                >
                  去数据清洗
                </Link>
              </div>
            }
          />
        ) : (
          <>
            {reviewSummary && reviewSummary.total > 0 ? (
              <div className="space-y-3">
                <div className="rounded-lg border border-gray-200 bg-gray-50/70 px-3.5 py-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-gray-600">
                    <span className="font-medium text-gray-800">
                      人工复核进度：{reviewSummary.approved + reviewSummary.discarded} /{' '}
                      {reviewSummary.total}（{reviewedPercent}%）
                    </span>
                    <div className="flex flex-wrap items-center gap-3">
                      <span>
                        待复核{' '}
                        <strong className="font-mono text-gray-900">{reviewSummary.pending}</strong>
                      </span>
                      <span className="text-success-700">
                        已通过 <strong className="font-mono">{reviewSummary.approved}</strong>
                      </span>
                      <span className="text-error-700">
                        已丢弃 <strong className="font-mono">{reviewSummary.discarded}</strong>
                      </span>
                    </div>
                  </div>
                  <Progress percent={reviewedPercent} className="mt-2" />
                </div>

                <div className="grid gap-3 md:grid-cols-3">
                  <div
                    className={`rounded-lg border p-3 transition-colors ${
                      triageZone === 'green'
                        ? 'border-primary-400 bg-primary-50/40'
                        : 'border-gray-200 bg-white'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setTriageZone(prev => (prev === 'green' ? '' : 'green'))
                          setResultPage(1)
                          setSelectedRowKeys([])
                        }}
                        className="text-left"
                      >
                        <span className="text-xs font-semibold text-success-700">
                          绿区 · 建议通过
                        </span>
                        <p className="mt-0.5 text-[11px] text-gray-500">≥85 分且无问题</p>
                      </button>
                      <div className="text-right font-mono text-xs">
                        <div className="font-semibold text-gray-900">
                          {reviewSummary.triage?.green ?? 0} 条
                        </div>
                        <div className="text-[11px] text-gray-500">
                          待审 {reviewSummary.triage_pending?.green ?? 0}
                        </div>
                      </div>
                    </div>
                    <div className="mt-2.5 flex items-center justify-end">
                      <Popconfirm
                        title={`一键通过绿区全部 ${reviewSummary.triage_pending?.green ?? 0} 条待审记录？`}
                        description="绿区均为高质量且无问题记录，确认后将全部标记为「已通过」。"
                        okText="确认全部通过"
                        onConfirm={() =>
                          handleBatchReviewByFilter('approved', {
                            triage_zone: 'green',
                            current_review_status: 'pending',
                            quality_score_min: undefined,
                            quality_score_max: undefined,
                            has_issues: undefined,
                            issue: undefined,
                            search: undefined,
                            date_from: undefined,
                            date_to: undefined,
                          })
                        }
                      >
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={
                            batchReviewByFilterMutation.isPending ||
                            !(reviewSummary.triage_pending?.green > 0)
                          }
                        >
                          一键通过待审
                        </Button>
                      </Popconfirm>
                    </div>
                  </div>

                  <div
                    className={`rounded-lg border p-3 transition-colors ${
                      triageZone === 'gray'
                        ? 'border-primary-400 bg-primary-50/40'
                        : 'border-gray-200 bg-white'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setTriageZone(prev => (prev === 'gray' ? '' : 'gray'))
                          setResultPage(1)
                          setSelectedRowKeys([])
                        }}
                        className="text-left"
                      >
                        <span className="text-xs font-semibold text-warning-700">
                          灰区 · 重点复核
                        </span>
                        <p className="mt-0.5 text-[11px] text-gray-500">40–85 分或含脱敏/问题</p>
                      </button>
                      <div className="text-right font-mono text-xs">
                        <div className="font-semibold text-gray-900">
                          {reviewSummary.triage?.gray ?? 0} 条
                        </div>
                        <div className="text-[11px] text-gray-500">
                          待审 {reviewSummary.triage_pending?.gray ?? 0}
                        </div>
                      </div>
                    </div>
                    <div className="mt-2.5 flex items-center justify-end">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          setTriageZone('gray')
                          setReviewStatus('pending')
                          setResultPage(1)
                          setSelectedRowKeys([])
                        }}
                      >
                        聚焦灰区待审
                      </Button>
                    </div>
                  </div>

                  <div
                    className={`rounded-lg border p-3 transition-colors ${
                      triageZone === 'red'
                        ? 'border-primary-400 bg-primary-50/40'
                        : 'border-gray-200 bg-white'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setTriageZone(prev => (prev === 'red' ? '' : 'red'))
                          setResultPage(1)
                          setSelectedRowKeys([])
                        }}
                        className="text-left"
                      >
                        <span className="text-xs font-semibold text-error-700">
                          红区 · 建议丢弃
                        </span>
                        <p className="mt-0.5 text-[11px] text-gray-500">&lt;40 分或空消息</p>
                      </button>
                      <div className="text-right font-mono text-xs">
                        <div className="font-semibold text-gray-900">
                          {reviewSummary.triage?.red ?? 0} 条
                        </div>
                        <div className="text-[11px] text-gray-500">
                          待审 {reviewSummary.triage_pending?.red ?? 0}
                        </div>
                      </div>
                    </div>
                    <div className="mt-2.5 flex items-center justify-end">
                      <Popconfirm
                        title={`一键丢弃红区全部 ${reviewSummary.triage_pending?.red ?? 0} 条待审记录？`}
                        description="丢弃后的脏数据不会进入下游质量评估、知识提取与洞察。"
                        okText="确认全部丢弃"
                        onConfirm={() =>
                          handleBatchReviewByFilter('discarded', {
                            triage_zone: 'red',
                            current_review_status: 'pending',
                            review_note: '红区自动筛除',
                            quality_score_min: undefined,
                            quality_score_max: undefined,
                            has_issues: undefined,
                            issue: undefined,
                            search: undefined,
                            date_from: undefined,
                            date_to: undefined,
                          })
                        }
                      >
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={
                            batchReviewByFilterMutation.isPending ||
                            !(reviewSummary.triage_pending?.red > 0)
                          }
                        >
                          一键丢弃待审
                        </Button>
                      </Popconfirm>
                    </div>
                  </div>
                </div>
              </div>
            ) : null}

            <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
              <div className="sm:col-span-2">
                <Input
                  value={searchKeyword}
                  onChange={value => {
                    setSearchKeyword(value)
                    setResultPage(1)
                    setSelectedRowKeys([])
                  }}
                  placeholder="搜索用户消息或 AI 回复关键词..."
                  aria-label="搜索清洗结果"
                />
              </div>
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
              <Select
                ariaLabel="问题类型筛选"
                options={ISSUE_FILTER_OPTIONS}
                value={issueFilter}
                onChange={value => {
                  setIssueFilter(value)
                  setResultPage(1)
                  setSelectedRowKeys([])
                }}
              />
              <Input
                type="number"
                value={minScore}
                onChange={value => {
                  setMinScore(value)
                  setResultPage(1)
                  setSelectedRowKeys([])
                }}
                placeholder="最低质量分"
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
                placeholder="最高质量分"
                aria-label="最高质量分"
              />
            </div>

            <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-3">
                <Checkbox
                  label="仅看有问题"
                  checked={onlyIssues}
                  onCheckedChange={checked => {
                    setOnlyIssues(checked === true)
                    setResultPage(1)
                    setSelectedRowKeys([])
                  }}
                />
                <DatePicker
                  value={dateRange}
                  onChange={value => {
                    setDateRange(value)
                    setResultPage(1)
                    setSelectedRowKeys([])
                  }}
                />
                {triageZone ? (
                  <button
                    type="button"
                    onClick={() => {
                      setTriageZone('')
                      setResultPage(1)
                      setSelectedRowKeys([])
                    }}
                    className="inline-flex items-center gap-1 rounded-full bg-primary-50 px-2.5 py-1 text-xs text-primary-700 hover:bg-primary-100"
                  >
                    <span>{TRIAGE_ZONE_LABELS[triageZone]}</span>
                    <LuX className="h-3 w-3" />
                  </button>
                ) : null}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="w-48">
                  <Select
                    ariaLabel="排序方式"
                    options={SORT_OPTIONS}
                    value={sortBy}
                    onChange={value => {
                      setSortBy(value)
                      setResultPage(1)
                      setSelectedRowKeys([])
                    }}
                  />
                </div>
                <div className="w-28">
                  <Select
                    ariaLabel="每页条数"
                    options={PAGE_SIZE_OPTIONS}
                    value={String(resultPageSize)}
                    onChange={value => {
                      setResultPageSize(Number(value))
                      setResultPage(1)
                      setSelectedRowKeys([])
                    }}
                  />
                </div>
              </div>
            </div>

            {hasActiveFilter && cleanedPagination && cleanedPagination.total > 0 ? (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-gray-200 bg-gray-50 px-3.5 py-2 text-xs text-gray-700">
                <span>
                  当前筛选条件共命中{' '}
                  <strong className="font-mono text-gray-900">{cleanedPagination.total}</strong>{' '}
                  条记录（支持跨页一键处理）
                </span>
                <div className="flex items-center gap-2">
                  <Popconfirm
                    title={`将当前筛选命中的全部 ${cleanedPagination.total} 条标记为「已通过」？`}
                    okText="确认全部通过"
                    onConfirm={() => handleBatchReviewByFilter('approved')}
                  >
                    <Button
                      size="sm"
                      variant="outline"
                      loading={batchReviewByFilterMutation.isPending}
                    >
                      筛选结果全部通过
                    </Button>
                  </Popconfirm>
                  <Popconfirm
                    title={`将当前筛选命中的全部 ${cleanedPagination.total} 条标记为「已丢弃」？`}
                    description="丢弃后将自动排除在下游评估、知识提取与洞察之外。"
                    okText="确认全部丢弃"
                    onConfirm={() => handleBatchReviewByFilter('discarded')}
                  >
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={batchReviewByFilterMutation.isPending}
                    >
                      筛选结果全部丢弃
                    </Button>
                  </Popconfirm>
                </div>
              </div>
            ) : null}

            {selectedRowKeys.length > 0 ? (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-primary-200 bg-primary-50/60 px-3.5 py-2 text-xs text-primary-900">
                <span>
                  已选择 <strong className="font-mono">{selectedRowKeys.length}</strong> 条清洗记录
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
                  pageSize={resultPageSize}
                  total={cleanedPagination.total}
                  onChange={page => {
                    setResultPage(page)
                    setSelectedRowKeys([])
                  }}
                  className="mt-3"
                />
              ) : null}
            </div>
          </>
        )}
      </div>

      <CleanedDataDrawer
        item={selectedResult}
        open={Boolean(selectedResult)}
        onClose={() => setSelectedResult(null)}
        onReviewSave={handleReviewSave}
        saving={reviewMutation.isPending}
      />
      <QuickTriageModal
        open={quickTriageOpen}
        items={quickTriageItems}
        onClose={() => setQuickTriageOpen(false)}
        onDecision={handleQuickRowDecision}
        onOpenDetail={item => setSelectedResult(item)}
        submitting={reviewMutation.isPending}
      />
      {currentDatasourceId ? (
        <CopilotDrawer
          open={copilotOpen}
          onClose={() => setCopilotOpen(false)}
          scopeType="cleaning_datasource"
          scopeId={currentDatasourceId}
          title="数据清洗 AI 助手"
          onCitationClick={async cit => {
            if (cit?.kind !== 'cleaned_record' || !cit?.id) return
            const localHit = cleanedItems.find(item => item.id === cit.id)
            if (localHit) {
              setSelectedResult(localHit)
              return
            }
            try {
              const detail = await getCleanedData(currentDatasourceId, cit.id)
              setSelectedResult(detail)
            } catch (err) {
              notify.error(getErrorMessage(err))
            }
          }}
        />
      ) : null}
    </section>
  )
}
