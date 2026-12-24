import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import { LuFlame, LuLightbulb, LuMessageSquare, LuRefreshCw, LuSparkles } from 'react-icons/lu'
import { AsyncState } from '../../components/common/AsyncState'
import { PageHeader } from '../../components/common/PageHeader'
import { PageLoading } from '../../components/common/PageLoading'
import { Badge } from '../../components/Badge'
import { Button } from '../../components/Button'
import { Chart } from '../../components/Chart'
import { Empty } from '../../components/Empty'
import { InsightComparisonCard } from '../../components/insight/InsightComparisonCard'
import { useClearStaleDatasource } from '../../hooks/useClearStaleDatasource'
import { useLatestInsightsQuery, useTriggerInsights } from '../../hooks/useInsights'
import { usePermissions } from '../../hooks/usePermissions'
import { useDatasourceStore } from '../../stores/datasourceStore'
import { getErrorMessage } from '../../lib/errorMessages'
import { formatDateTime } from '../../lib/format'
import { notify } from '../../lib/toast'

const SEVERITY_META = {
  high: { label: '高优先', variant: 'error' },
  medium: { label: '中优先', variant: 'warning' },
  low: { label: '低优先', variant: 'info' },
}

export default function Insights() {
  const { canWrite } = usePermissions()
  const currentDatasourceId = useDatasourceStore(state => state.currentId)
  const insightsQuery = useLatestInsightsQuery(currentDatasourceId)
  const triggerMutation = useTriggerInsights()

  useClearStaleDatasource(insightsQuery.error, currentDatasourceId)

  const data = insightsQuery.data
  const sentimentData = useMemo(() => {
    const dist = data?.sentiment_distribution || {}
    return Object.entries(dist).map(([name, val]) => {
      const num = Number(val) || 0
      return { name, value: num <= 1 ? Math.round(num * 100) : Math.round(num) }
    })
  }, [data])

  const intentData = useMemo(() => {
    const dist = data?.intent_distribution || {}
    return Object.entries(dist)
      .sort((a, b) => Number(b[1]) - Number(a[1]))
      .slice(0, 8)
      .map(([name, value]) => ({ name, value: Number(value) || 0 }))
  }, [data])

  const painPoints = data?.pain_points || []
  const topQuestions = data?.top_questions || []
  const emergingTopics = data?.emerging_topics || []
  const hasSummaryContent =
    sentimentData.length > 0 ||
    intentData.length > 0 ||
    topQuestions.length > 0 ||
    emergingTopics.length > 0
  const isPendingExtraction =
    data?.status === 'running' || data?.status === 'pending' || triggerMutation.isPending
  const hasInsight = Boolean(
    data &&
    data.status !== 'empty' &&
    (painPoints.length > 0 || hasSummaryContent || isPendingExtraction)
  )

  const handleRunInsight = async () => {
    if (!currentDatasourceId) return
    try {
      await triggerMutation.mutateAsync({
        datasourceId: currentDatasourceId,
        payload: { analyze_sentiment: true, identify_trends: true, find_pain_points: true },
      })
      notify.success('洞察分析任务已入队，完成后自动更新看板')
    } catch (err) {
      if ((err?.status ?? err?.response?.status) === 428) return
      notify.error(getErrorMessage(err))
    }
  }

  return (
    <section className="space-y-6">
      <PageHeader
        index="05"
        eyebrow="Insights"
        title="对话洞察"
        description="聚合客户意图分布、情感倾向、高频痛点与新兴话题，辅助客服话术与知识库优化。"
        actions={
          <>
            <Button
              variant="outline"
              icon={<LuRefreshCw className="h-4 w-4" />}
              onClick={() => insightsQuery.refetch()}
              disabled={!currentDatasourceId}
            >
              刷新
            </Button>
            {canWrite ? (
              <Button
                icon={<LuSparkles className="h-4 w-4" />}
                loading={triggerMutation.isPending}
                disabled={!currentDatasourceId || triggerMutation.isPending}
                onClick={handleRunInsight}
              >
                发起洞察分析
              </Button>
            ) : null}
          </>
        }
      />

      {!currentDatasourceId ? (
        <Empty
          title="尚未选择数据源"
          description="在顶部「数据源选择器」中选择数据源后查看对话洞察。"
          action={
            <Link
              to="/data-sources"
              className="inline-flex h-8 items-center rounded border border-gray-300 px-3 text-xs text-gray-700 hover:bg-gray-50"
            >
              去数据源管理
            </Link>
          }
        />
      ) : insightsQuery.isLoading ? (
        <PageLoading
          variant="metrics"
          hideHeader
          label="正在加载对话洞察..."
          onRetry={() => insightsQuery.refetch()}
        />
      ) : insightsQuery.isError ? (
        <AsyncState error={insightsQuery.error} onRetry={() => insightsQuery.refetch()} />
      ) : !hasInsight ? (
        <Empty
          title="暂无洞察分析结果"
          description="当前数据源还没有已完成的洞察分析任务，点击右上角「发起洞察分析」生成首份洞察。"
          action={
            canWrite ? (
              <Button size="sm" onClick={handleRunInsight} loading={triggerMutation.isPending}>
                发起洞察分析
              </Button>
            ) : null
          }
        />
      ) : (
        <>
          {data.created_at ? (
            <p className="font-mono text-xs text-gray-500">
              最近分析完成于 {formatDateTime(data.created_at)}
            </p>
          ) : null}

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <Chart
              title="情感倾向分布（%）"
              type="pie"
              data={sentimentData}
              height={300}
              centerLabel="占比分布"
              centerValue="100%"
              emptyText="暂无情感分布数据"
            />
            <Chart
              title="客户意图分布（Top 8）"
              type="bar"
              data={intentData}
              height={300}
              className="lg:col-span-2"
              emptyText="暂无意图分布数据"
            />
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <div className="surface-card p-5 lg:col-span-2">
              <div className="mb-4 flex items-center gap-2 border-b border-gray-100 pb-3">
                <LuFlame className="h-4 w-4 text-primary-600" aria-hidden="true" />
                <h2 className="font-display text-lg font-normal text-gray-900">核心客户痛点</h2>
              </div>
              {painPoints.length === 0 ? (
                <p className="text-sm text-gray-500">
                  {isPendingExtraction
                    ? '痛点提取中，完成后将自动展示识别结果…'
                    : `已完成本轮洞察分析（覆盖 ${intentData.length} 类意图、${topQuestions.length} 个高频提问），当前样本中未聚出显著负面痛点。`}
                </p>
              ) : (
                <ul className="divide-y divide-gray-100">
                  {painPoints.map(item => {
                    const severity = SEVERITY_META[item.severity] || {
                      label: item.severity || '一般',
                      variant: 'default',
                    }
                    return (
                      <li key={item.issue} className="py-3 first:pt-0 last:pb-0">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <Badge
                              variant={severity.variant}
                              size="sm"
                              className="whitespace-nowrap"
                            >
                              {severity.label}
                            </Badge>
                            <span className="font-medium text-gray-900">{item.issue}</span>
                          </div>
                          <span className="font-mono text-xs text-gray-500">
                            提及 {item.frequency} 次
                          </span>
                        </div>
                        {item.suggestions ? (
                          <p className="mt-1.5 flex items-start gap-1.5 text-xs leading-relaxed text-gray-600">
                            <LuLightbulb
                              className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning-600"
                              aria-hidden="true"
                            />
                            <span>{item.suggestions}</span>
                          </p>
                        ) : null}
                      </li>
                    )
                  })}
                </ul>
              )}
            </div>

            <div className="space-y-6">
              <div className="surface-card p-5">
                <div className="mb-3 flex items-center gap-2 border-b border-gray-100 pb-3">
                  <LuMessageSquare className="h-4 w-4 text-primary-600" aria-hidden="true" />
                  <h2 className="font-display text-lg font-normal text-gray-900">高频提问 TOP</h2>
                </div>
                {topQuestions.length === 0 ? (
                  <p className="text-sm text-gray-500">暂无高频提问统计。</p>
                ) : (
                  <ol className="space-y-2.5 text-sm">
                    {topQuestions.slice(0, 6).map((q, idx) => (
                      <li key={q.question} className="flex items-start justify-between gap-2">
                        <span className="min-w-0 flex-1 text-gray-800">
                          <span className="mr-2 font-mono text-xs text-gray-400">
                            {String(idx + 1).padStart(2, '0')}
                          </span>
                          {q.question}
                        </span>
                        <span className="shrink-0 font-mono text-xs text-gray-500">
                          {q.frequency} 次
                        </span>
                      </li>
                    ))}
                  </ol>
                )}
              </div>

              <div className="surface-card p-5">
                <h2 className="mb-3 border-b border-gray-100 pb-3 font-display text-lg font-normal text-gray-900">
                  新兴话题
                </h2>
                {emergingTopics.length === 0 ? (
                  <p className="text-sm text-gray-500">暂无新兴话题。</p>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {emergingTopics.map(topic => (
                      <Badge key={topic} variant="info" size="sm">
                        # {topic}
                      </Badge>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>

          <InsightComparisonCard datasourceId={currentDatasourceId} />
        </>
      )}
    </section>
  )
}
