import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { format } from 'date-fns'
import {
  LuBookOpen,
  LuDatabase,
  LuDownload,
  LuFileText,
  LuRefreshCw,
  LuRotateCcw,
  LuSparkles,
  LuWand2,
} from 'react-icons/lu'
import { AsyncState } from '../../components/common/AsyncState'
import { PageLoading } from '../../components/common/PageLoading'
import { PageHeader } from '../../components/common/PageHeader'
import { Button } from '../../components/Button'
import { Chart } from '../../components/Chart'
import { Empty } from '../../components/Empty'
import { Popconfirm } from '../../components/Popconfirm'
import { StatCard } from '../../components/StatCard'
import { Table } from '../../components/Table'
import { AgentStatusBadge } from '../../components/business/AgentStatusBadge'
import { LlmCostCard } from '../../components/dashboard/LlmCostCard'
import { InsightComparisonCard } from '../../components/insight/InsightComparisonCard'
import { seedDemoData } from '../../api/demo'
import { useDashboard } from '../../hooks/useDashboard'
import { usePermissions } from '../../hooks/usePermissions'
import { useDatasourceStore } from '../../stores/datasourceStore'
import { downloadTextFile, toCsv } from '../../lib/download'
import { getErrorMessage } from '../../lib/errorMessages'
import { formatDateTime } from '../../lib/format'
import { notify } from '../../lib/toast'

const STAT_ICONS = {
  datasources: <LuDatabase className="h-5 w-5" />,
  tasks: <LuWand2 className="h-5 w-5" />,
  knowledge: <LuBookOpen className="h-5 w-5" />,
  reports: <LuFileText className="h-5 w-5" />,
}

const STAT_COLORS = {
  datasources: 'primary',
  tasks: 'info',
  knowledge: 'success',
  reports: 'warning',
}

const TASK_TYPE_LABELS = {
  clean: '清洗',
  evaluate: '评估',
  extract: '提取',
  analyze: '洞察',
  report: '报告',
}

const TASK_COLUMNS = [
  {
    key: 'id',
    title: '任务 ID',
    render: (_, task) => <span className="font-mono text-xs">{String(task.id).slice(0, 8)}</span>,
  },
  {
    key: 'task_type',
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
    key: 'created_at',
    title: '创建时间',
    dataIndex: 'created_at',
    render: value => formatDateTime(value),
  },
]

export default function Dashboard() {
  const { isAdmin } = usePermissions()
  const queryClient = useQueryClient()
  const currentDatasourceId = useDatasourceStore(state => state.currentId)
  const setCurrentDatasourceId = useDatasourceStore(state => state.setCurrentId)
  const [demoBusy, setDemoBusy] = useState(false)
  const { stats, qualityDistribution, trendData, recentTasks, isLoading, error, refetch } =
    useDashboard(currentDatasourceId)

  const handleSeedDemo = async reset => {
    setDemoBusy(true)
    try {
      const result = await seedDemoData({ reset })
      if (result?.datasource_id && (!currentDatasourceId || reset)) {
        setCurrentDatasourceId(result.datasource_id)
      }
      await queryClient.invalidateQueries()
      await refetch()
      notify.success(
        reset
          ? `演示数据已重置并重建（${result.dialogues} 条对话 / ${result.faqs} 条知识 / ${result.reports} 份报告）`
          : `演示数据初始化完成（${result.dialogues} 条对话 / ${result.faqs} 条知识 / ${result.reports} 份报告）`
      )
    } catch (err) {
      notify.error(getErrorMessage(err))
    } finally {
      setDemoBusy(false)
    }
  }

  const handleExport = () => {
    const rows = [
      ['指标', '数值'],
      ...stats.map(stat => [stat.label, stat.value]),
      [],
      ['最近 7 天', '任务数'],
      ...trendData.map(item => [item.name, item.value]),
    ]
    downloadTextFile(`dashboard-${format(new Date(), 'yyyyMMdd')}.csv`, toCsv(rows))
  }

  if (error) {
    return <AsyncState error={error} onRetry={refetch} />
  }

  if (isLoading) {
    return <PageLoading variant="metrics" label="正在加载数据概览..." onRetry={refetch} />
  }

  const totalTasks = stats.find(stat => stat.key === 'tasks')?.value ?? 0
  const hasHistoricalTasks = totalTasks > 0 || recentTasks.length > 0

  return (
    <section className="space-y-6">
      <PageHeader
        index="01"
        eyebrow="Overview"
        title="数据概览"
        description="数据源、清洗、知识库与报告的概览，每 30 秒自动刷新。"
        actions={
          <>
            {isAdmin ? (
              <>
                <Popconfirm
                  title="初始化演示数据？"
                  description="将幂等补齐示例数据源、清洗对话、质量评估、知识库与报告，不影响现有业务数据。"
                  okText="确认初始化"
                  onConfirm={() => handleSeedDemo(false)}
                >
                  <Button
                    variant="outline"
                    disabled={demoBusy}
                    icon={<LuSparkles className="h-4 w-4" />}
                  >
                    初始化演示数据
                  </Button>
                </Popconfirm>
                <Popconfirm
                  title="重置演示数据？"
                  description="将清空当前租户预置的演示数据并重新生成，不影响非演示业务数据。"
                  okText="确认重置"
                  onConfirm={() => handleSeedDemo(true)}
                >
                  <Button
                    variant="outline"
                    disabled={demoBusy}
                    icon={<LuRotateCcw className="h-4 w-4" />}
                  >
                    重置演示数据
                  </Button>
                </Popconfirm>
              </>
            ) : null}
            <Button
              variant="outline"
              icon={<LuRefreshCw className="h-4 w-4" />}
              onClick={() => refetch()}
            >
              刷新
            </Button>
            <Button
              variant="outline"
              icon={<LuDownload className="h-4 w-4" />}
              onClick={handleExport}
            >
              导出
            </Button>
          </>
        }
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4 lg:gap-5">
        {stats.map(stat => (
          <StatCard
            key={stat.key}
            title={stat.label}
            value={stat.value}
            icon={STAT_ICONS[stat.key]}
            color={STAT_COLORS[stat.key]}
          />
        ))}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Chart
          title="处理量趋势（最近 7 天）"
          type="line"
          data={trendData}
          height={320}
          className="lg:col-span-2"
          emptyText={hasHistoricalTasks ? '近 7 天暂无处理量' : '暂无数据'}
          emptyDescription={
            hasHistoricalTasks
              ? '近 7 天内未产生新的处理任务，可前往查看历史任务记录。'
              : '数据接入后展示'
          }
          emptyAction={
            hasHistoricalTasks ? (
              <Link
                to="/data-cleaning"
                className="inline-flex h-8 items-center rounded-lg border border-gray-300 bg-white px-3 text-xs font-medium text-gray-700 transition-colors hover:bg-gray-50"
              >
                查看全部任务
              </Link>
            ) : null
          }
        />
        {currentDatasourceId ? (
          <Chart
            title="质量分布（最近 100 条样本）"
            type="pie"
            data={qualityDistribution}
            height={320}
          />
        ) : (
          <div className="border border-gray-200 bg-white p-5">
            <h3 className="border-b border-gray-100 pb-3 font-display text-lg font-normal text-gray-900">
              质量分布
            </h3>
            <div className="mt-4">
              <Empty
                title="尚未选择数据源"
                description="在顶部「数据源选择器」中选择数据源后展示质量分布。"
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
          </div>
        )}
      </div>

      <InsightComparisonCard datasourceId={currentDatasourceId} />

      <LlmCostCard />

      <div className="surface-card overflow-hidden">
        <div className="flex items-baseline justify-between gap-2 border-b border-gray-200 px-5 py-4">
          <h2 className="font-display text-lg font-normal text-gray-900">最近任务</h2>
          <Link
            to="/data-cleaning"
            className="link-quiet font-mono text-[10px] uppercase tracking-[0.14em]"
          >
            查看全部
          </Link>
        </div>
        <Table
          columns={TASK_COLUMNS}
          dataSource={recentTasks}
          emptyText="暂无任务"
          caption="最近任务"
        />
      </div>
    </section>
  )
}
