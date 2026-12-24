import { useCallback, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { format } from 'date-fns'
import { LuDownload, LuPlus, LuRefreshCw } from 'react-icons/lu'
import { AsyncState } from '../../components/common/AsyncState'
import { PageLoading } from '../../components/common/PageLoading'
import { PageHeader } from '../../components/common/PageHeader'
import { Badge } from '../../components/Badge'
import { Button } from '../../components/Button'
import { Empty } from '../../components/Empty'
import { Input } from '../../components/Input'
import { Pagination } from '../../components/Pagination'
import { Progress } from '../../components/Progress'
import { Select } from '../../components/Select'
import { Table } from '../../components/Table'
import { CreateEvaluationModal } from '../../components/quality/CreateEvaluationModal'
import { RunComparisonPanel } from '../../components/quality/RunComparisonPanel'
import { useQualityResultsQuery, qualityKeys } from '../../hooks/useQuality'
import { useClearStaleDatasource } from '../../hooks/useClearStaleDatasource'
import { useTaskStream } from '../../hooks/useTaskStream'
import { useDatasourceStore } from '../../stores/datasourceStore'
import { downloadTextFile, toCsv } from '../../lib/download'
import { EVALUATION_DIMENSIONS, dimensionLabel } from '../../lib/evaluation'
import { formatDateTime } from '../../lib/format'
import { countQualityLevels, qualityLevelForScore, QUALITY_LEVELS } from '../../lib/quality'

const PAGE_SIZE = 10

const LEVEL_PROGRESS_COLORS = {
  excellent: 'success',
  good: 'info',
  fair: 'warning',
  poor: 'error',
}

const REVIEW_FILTER_OPTIONS = [
  { label: '全部复核状态', value: '' },
  { label: '仅看待复核', value: 'needs_review' },
  { label: '无需复核', value: 'passed' },
]

function extractWeakDimensions(dimensions) {
  if (!dimensions || typeof dimensions !== 'object') return []
  return EVALUATION_DIMENSIONS.reduce((acc, dim) => {
    const raw = dimensions[dim.key]
    const score = typeof raw === 'object' && raw !== null ? raw.score : raw
    const hasIssues = Array.isArray(raw?.issues) && raw.issues.length > 0
    if ((typeof score === 'number' && score < 75) || hasIssues) {
      acc.push({ key: dim.key, label: dimensionLabel(dim.key), score })
    }
    return acc
  }, [])
}

function OverviewCards({ distribution, sampleCount }) {
  const total = distribution.reduce((sum, item) => sum + item.value, 0)
  return (
    <div className="space-y-2.5">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {QUALITY_LEVELS.map(level => {
          const entry = distribution.find(item => item.key === level.key)
          const value = entry?.value ?? 0
          const percent = total > 0 ? Math.round((value / total) * 100) : 0
          return (
            <div key={level.key} className="rounded-md border border-gray-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <span className="text-sm text-gray-600">{level.label}</span>
                <Badge variant={level.variant} size="sm">
                  {value}
                </Badge>
              </div>
              <p className="mt-2 text-2xl font-bold text-gray-900">
                {total > 0 ? `${percent}%` : '—'}
              </p>
              <Progress
                percent={percent}
                color={LEVEL_PROGRESS_COLORS[level.key] || level.variant}
                className="mt-2"
              />
            </div>
          )
        })}
      </div>
      {sampleCount > 0 && sampleCount < 10 ? (
        <p className="text-xs text-gray-500">
          样本较少（n={sampleCount}），当前均值与占比指标仅供参考。
        </p>
      ) : null}
    </div>
  )
}

export default function QualityAssessment() {
  const currentDatasourceId = useDatasourceStore(state => state.currentId)
  const [page, setPage] = useState(1)
  const [reviewFilter, setReviewFilter] = useState('')
  const [keyword, setKeyword] = useState('')
  const [createOpen, setCreateOpen] = useState(false)

  const queryClient = useQueryClient()
  const seenCompleted = useRef(new Set())

  const listQuery = useQualityResultsQuery(currentDatasourceId, {
    page,
    limit: PAGE_SIZE,
    sort: '-created_at',
  })
  const overviewQuery = useQualityResultsQuery(currentDatasourceId, {
    page: 1,
    limit: 100,
    sort: '-created_at',
  })
  useClearStaleDatasource(listQuery.error, currentDatasourceId)

  const handleTasks = useCallback(
    payload => {
      const fresh = (payload?.items || []).filter(
        task =>
          task.task_type === 'evaluate' &&
          task.status === 'completed' &&
          !seenCompleted.current.has(task.id)
      )
      if (fresh.length === 0) return
      fresh.forEach(task => seenCompleted.current.add(task.id))
      queryClient.invalidateQueries({ queryKey: qualityKeys.all })
    },
    [queryClient]
  )
  useTaskStream(Boolean(currentDatasourceId), { onTasks: handleTasks })

  const items = useMemo(() => listQuery.data?.items || [], [listQuery.data])
  const filteredItems = useMemo(() => {
    const q = keyword.trim().toLowerCase()
    return items.filter(item => {
      if (reviewFilter === 'needs_review' && !item.needs_review) return false
      if (reviewFilter === 'passed' && item.needs_review) return false
      if (!q) return true
      const haystack = [item.user_message, item.ai_response, item.agent_version, item.id]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
      return haystack.includes(q)
    })
  }, [items, reviewFilter, keyword])
  const listTotal = listQuery.data?.pagination?.total
  const overviewItems = useMemo(() => {
    if (Array.isArray(overviewQuery.data?.items)) return overviewQuery.data.items
    if (typeof listTotal === 'number' && listTotal <= items.length) return items
    return null
  }, [overviewQuery.data, listTotal, items])
  const distribution = useMemo(() => countQualityLevels(overviewItems || []), [overviewItems])
  const distTotal = useMemo(
    () => distribution.reduce((sum, item) => sum + item.value, 0),
    [distribution]
  )
  const effectiveSummary = overviewQuery.data?.summary || listQuery.data?.summary
  const sampleTotal = effectiveSummary?.total ?? distTotal
  const avgScoreText = useMemo(() => {
    if (sampleTotal > 0 && Number.isFinite(Number(effectiveSummary?.avg_overall_score))) {
      return Number(effectiveSummary.avg_overall_score).toFixed(1)
    }
    if (distTotal > 0 && Array.isArray(overviewItems)) {
      const sum = overviewItems.reduce((acc, item) => acc + (Number(item.overall_score) || 0), 0)
      return (sum / distTotal).toFixed(1)
    }
    return '—'
  }, [sampleTotal, effectiveSummary, distTotal, overviewItems])
  const excellentRateText = useMemo(() => {
    if (distTotal <= 0) return '—'
    const excellentCount = distribution.find(item => item.key === 'excellent')?.value ?? 0
    return `${Math.round((excellentCount / distTotal) * 100)}%`
  }, [distTotal, distribution])
  const pagination = listQuery.data?.pagination

  const handleExportCsv = () => {
    const rows = [
      [
        '评估ID',
        '总分',
        '等级',
        '复核状态',
        '用户消息',
        'AI回复',
        '短板维度',
        'Agent版本',
        '创建时间',
      ],
      ...filteredItems.map(item => [
        item.id,
        Number(item.overall_score ?? 0).toFixed(1),
        qualityLevelForScore(item.overall_score).label,
        item.needs_review ? '待复核' : '无需复核',
        item.user_message || '',
        item.ai_response || '',
        extractWeakDimensions(item.dimensions)
          .map(d => `${d.label}${typeof d.score === 'number' ? `(${d.score})` : ''}`)
          .join(' / '),
        item.agent_version || '',
        formatDateTime(item.created_at),
      ]),
    ]
    downloadTextFile(`quality-assessment-${format(new Date(), 'yyyyMMdd')}.csv`, toCsv(rows))
  }

  const columns = [
    {
      key: 'score',
      title: '总分',
      dataIndex: 'overall_score',
      render: value => {
        const level = qualityLevelForScore(value)
        return (
          <div className="flex items-center gap-2 whitespace-nowrap">
            <span className="font-mono text-base font-bold text-gray-900">
              {Number(value ?? 0).toFixed(1)}
            </span>
            <Badge variant={level.variant} size="sm" className="shrink-0 whitespace-nowrap">
              {level.label}
            </Badge>
          </div>
        )
      },
    },
    {
      key: 'dialogue',
      title: '对话摘要',
      render: (_, item) =>
        item.user_message || item.ai_response ? (
          <div className="max-w-[280px] space-y-0.5 text-xs">
            <p className="truncate font-medium text-gray-900" title={item.user_message || ''}>
              问：{item.user_message || '—'}
            </p>
            <p className="truncate text-gray-500" title={item.ai_response || ''}>
              答：{item.ai_response || '—'}
            </p>
          </div>
        ) : (
          <span className="text-xs text-gray-400">—</span>
        ),
    },
    {
      key: 'weak_dims',
      title: '短板维度',
      render: (_, item) => {
        const weak = extractWeakDimensions(item.dimensions)
        if (weak.length === 0) return <span className="text-xs text-gray-400">无明显短板</span>
        return (
          <div className="flex flex-wrap gap-1">
            {weak.slice(0, 3).map(dim => (
              <Badge key={dim.key} variant="warning" size="sm">
                {dim.label}
                {typeof dim.score === 'number' ? ` ${dim.score}` : ''}
              </Badge>
            ))}
          </div>
        )
      },
    },
    {
      key: 'needs_review',
      title: '复核状态',
      dataIndex: 'needs_review',
      render: value =>
        value ? (
          <Badge variant="warning" size="sm" className="whitespace-nowrap">
            待复核
          </Badge>
        ) : (
          <Badge variant="success" size="sm" className="whitespace-nowrap">
            无需复核
          </Badge>
        ),
    },
    {
      key: 'agent',
      title: 'Agent 版本',
      dataIndex: 'agent_version',
      render: value => <span className="whitespace-nowrap">{value || '—'}</span>,
    },
    {
      key: 'created_at',
      title: '创建时间',
      dataIndex: 'created_at',
      render: value => <span className="whitespace-nowrap">{formatDateTime(value)}</span>,
    },
    {
      key: 'actions',
      title: '操作',
      render: (_, item) => (
        <Link
          to={`/quality-assessment/${item.id}`}
          className="whitespace-nowrap text-sm text-primary-600 hover:text-primary-700"
        >
          查看详情
        </Link>
      ),
    },
  ]

  return (
    <section className="space-y-6">
      <PageHeader
        index="04"
        eyebrow="Evaluation"
        title="质量评估"
        description="5 维质量评估（0–100），等级按分数计算；4 档分布取最近 100 条样本。"
        actions={
          <>
            <Button
              variant="outline"
              icon={<LuRefreshCw className="h-4 w-4" />}
              onClick={() => {
                listQuery.refetch()
                overviewQuery.refetch()
              }}
            >
              刷新
            </Button>
            <Button
              icon={<LuPlus className="h-4 w-4" />}
              onClick={() => setCreateOpen(true)}
              disabled={!currentDatasourceId}
            >
              新建评估任务
            </Button>
          </>
        }
      />

      {!currentDatasourceId ? (
        <Empty
          title="尚未选择数据源"
          description="在顶部「数据源选择器」中选择数据源后查看评估结果。"
          action={
            <Link
              to="/data-sources"
              className="inline-flex h-8 items-center rounded border border-gray-300 px-3 text-xs text-gray-700 hover:bg-gray-50"
            >
              去数据源管理
            </Link>
          }
        />
      ) : listQuery.isError ? (
        <AsyncState error={listQuery.error} onRetry={() => listQuery.refetch()} />
      ) : listQuery.isLoading || (overviewItems === null && overviewQuery.isLoading) ? (
        <PageLoading
          variant="metrics"
          hideHeader
          label="正在加载评估结果..."
          onRetry={() => {
            listQuery.refetch()
            overviewQuery.refetch()
          }}
        />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-4 text-sm text-gray-600">
            <span>
              平均分：
              <span className="font-semibold text-gray-900">{avgScoreText}</span>
              {avgScoreText === '—' ? (
                <span className="ml-1 text-xs text-gray-400">（暂无样本）</span>
              ) : null}
            </span>
            <span>
              优秀率：
              <span className="font-semibold text-gray-900">{excellentRateText}</span>
            </span>
            <span className="inline-flex items-center gap-1.5">
              待复核：
              {(effectiveSummary?.needs_review_count ?? 0) > 0 ? (
                <Badge variant="warning" size="sm">
                  {effectiveSummary.needs_review_count}
                </Badge>
              ) : (
                <span className="font-semibold text-gray-900">0</span>
              )}
            </span>
            <span>
              样本总数：<span className="font-semibold text-gray-900">{sampleTotal}</span>
            </span>
          </div>

          <OverviewCards distribution={distribution} sampleCount={sampleTotal || distTotal} />

          <RunComparisonPanel datasourceId={currentDatasourceId} />

          <div className="rounded-md border border-gray-200 bg-white p-4">
            <div className="mb-3 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <h2 className="text-lg font-semibold text-gray-900">评估结果</h2>
              <div className="flex flex-wrap items-center gap-2">
                <div className="w-40">
                  <Select
                    options={REVIEW_FILTER_OPTIONS}
                    value={reviewFilter}
                    placeholder="全部复核状态"
                    onChange={setReviewFilter}
                    ariaLabel="按复核状态筛选"
                  />
                </div>
                <div className="w-52">
                  <Input
                    value={keyword}
                    onChange={setKeyword}
                    placeholder="搜索对话或评估 ID"
                    aria-label="搜索评估结果"
                  />
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  icon={<LuDownload className="h-3.5 w-3.5" />}
                  onClick={handleExportCsv}
                  disabled={filteredItems.length === 0}
                >
                  导出 CSV
                </Button>
              </div>
            </div>
            <Table
              columns={columns}
              dataSource={filteredItems}
              loading={listQuery.isLoading}
              emptyText={
                reviewFilter || keyword.trim()
                  ? '暂无符合条件的评估结果'
                  : '暂无评估结果，先新建评估任务'
              }
              caption="质量评估结果列表"
            />
            {pagination && pagination.total > 0 ? (
              <Pagination
                current={page}
                pageSize={PAGE_SIZE}
                total={pagination.total}
                onChange={setPage}
                className="mt-3"
              />
            ) : null}
          </div>
        </>
      )}

      <CreateEvaluationModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        datasourceId={currentDatasourceId}
      />
    </section>
  )
}
