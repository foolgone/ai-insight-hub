import { Suspense, lazy, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { LuFilePlus2, LuRefreshCw } from 'react-icons/lu'
import { AsyncState } from '../../components/common/AsyncState'
import { PageLoading } from '../../components/common/PageLoading'
import { PageHeader } from '../../components/common/PageHeader'
import { Button } from '../../components/Button'
import { Empty } from '../../components/Empty'
import { Input } from '../../components/Input'
import { Pagination } from '../../components/Pagination'
import { Select } from '../../components/Select'
import { Tabs } from '../../components/Tabs'
import { ReportPreview } from '../../components/business/ReportPreview'
import { CreateReportModal } from '../../components/reports/CreateReportModal'
import { useDeleteReport, useReportsQuery } from '../../hooks/useReports'

const ReportDetailModal = lazy(() =>
  import('../../components/reports/ReportDetailModal').then(mod => ({
    default: mod.ReportDetailModal,
  }))
)
import { downloadReport } from '../../api/reports'
import { useDatasourceStore } from '../../stores/datasourceStore'
import { downloadBlobFile } from '../../lib/download'
import { getErrorMessage } from '../../lib/errorMessages'
import { notify } from '../../lib/toast'

const PAGE_SIZE = 9

const FORMAT_EXTENSIONS = { markdown: 'md', excel: 'xlsx', pdf: 'pdf' }

const TYPE_TABS = [
  { key: 'all', label: '全部' },
  { key: 'quality', label: '质量分析' },
  { key: 'knowledge', label: '知识库' },
  { key: 'insight', label: '洞察' },
  { key: 'comprehensive', label: '综合分析' },
]

const FORMAT_OPTIONS = [
  { label: '全部格式', value: '' },
  { label: 'Markdown', value: 'markdown' },
  { label: 'Excel', value: 'excel' },
  { label: 'PDF', value: 'pdf' },
]

export default function Reports() {
  const currentDatasourceId = useDatasourceStore(state => state.currentId)
  const [activeType, setActiveType] = useState('all')
  const [formatFilter, setFormatFilter] = useState('')
  const [keyword, setKeyword] = useState('')
  const [page, setPage] = useState(1)
  const [createOpen, setCreateOpen] = useState(false)
  const [detailReport, setDetailReport] = useState(null)
  const [downloadingId, setDownloadingId] = useState(null)

  const params = useMemo(
    () => ({
      page,
      limit: PAGE_SIZE,
      sort: '-created_at',
      ...(activeType === 'all' ? {} : { report_type: activeType }),
    }),
    [page, activeType]
  )

  const reportsQuery = useReportsQuery(currentDatasourceId, params)
  const deleteMutation = useDeleteReport()

  const reports = useMemo(() => reportsQuery.data?.items || [], [reportsQuery.data])
  const filteredReports = useMemo(() => {
    const q = keyword.trim().toLowerCase()
    return reports.filter(report => {
      if (formatFilter && report.format !== formatFilter) return false
      if (!q) return true
      const haystack = [report.title, report.data?.summary, report.report_type, report.format]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
      return haystack.includes(q)
    })
  }, [reports, formatFilter, keyword])
  const pagination = reportsQuery.data?.pagination

  const handleDownload = async report => {
    setDownloadingId(report.id)
    try {
      const blob = await downloadReport(report.id)
      const extension = FORMAT_EXTENSIONS[report.format] || 'md'
      downloadBlobFile(`report-${report.id}.${extension}`, blob)
    } catch (error) {
      notify.error(getErrorMessage(error))
    } finally {
      setDownloadingId(null)
    }
  }

  const handleDelete = async report => {
    try {
      await deleteMutation.mutateAsync(report.id)
      notify.success('报告已删除')
    } catch (error) {
      notify.error(getErrorMessage(error))
    }
  }

  return (
    <section className="space-y-6">
      <PageHeader
        index="09"
        eyebrow="Reports"
        title="报告中心"
        description="按需生成 4 类分析报告（markdown / excel / pdf），生成中每 3 秒刷新状态。"
        actions={
          <>
            <Button
              variant="outline"
              icon={<LuRefreshCw className="h-4 w-4" />}
              onClick={() => reportsQuery.refetch()}
              disabled={!currentDatasourceId}
            >
              刷新
            </Button>
            <Button
              icon={<LuFilePlus2 className="h-4 w-4" />}
              onClick={() => setCreateOpen(true)}
              disabled={!currentDatasourceId}
            >
              生成报告
            </Button>
          </>
        }
      />

      {!currentDatasourceId ? (
        <Empty
          title="尚未选择数据源"
          description="在顶部「数据源选择器」中选择数据源后生成/查看报告。"
          action={
            <Link
              to="/data-sources"
              className="inline-flex h-8 items-center rounded border border-gray-300 px-3 text-xs text-gray-700 hover:bg-gray-50"
            >
              去数据源管理
            </Link>
          }
        />
      ) : (
        <>
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <Tabs
              items={TYPE_TABS}
              value={activeType}
              onChange={value => {
                setActiveType(value)
                setPage(1)
              }}
            />
            <div className="flex flex-wrap items-center gap-2">
              <div className="w-36">
                <Select
                  options={FORMAT_OPTIONS}
                  value={formatFilter}
                  placeholder="全部格式"
                  onChange={setFormatFilter}
                  ariaLabel="按格式筛选报告"
                />
              </div>
              <div className="w-56">
                <Input
                  type="search"
                  value={keyword}
                  onChange={setKeyword}
                  placeholder="搜索报告标题或摘要"
                  aria-label="搜索报告"
                />
              </div>
            </div>
          </div>

          {reportsQuery.isError ? (
            <AsyncState error={reportsQuery.error} onRetry={() => reportsQuery.refetch()} />
          ) : reportsQuery.isLoading ? (
            <PageLoading
              variant="list"
              hideHeader
              label="正在加载报告..."
              onRetry={() => reportsQuery.refetch()}
            />
          ) : filteredReports.length === 0 ? (
            <Empty
              title={formatFilter || keyword.trim() ? '暂无符合条件的报告' : '暂无报告'}
              description={
                formatFilter || keyword.trim()
                  ? '请调整搜索关键词或格式筛选条件。'
                  : '点击「生成报告」选择报告类型与格式，生成完成后可预览/下载。'
              }
            />
          ) : (
            <>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                {filteredReports.map(report => (
                  <ReportPreview
                    key={report.id}
                    report={report}
                    downloading={downloadingId === report.id}
                    onPreview={item => setDetailReport(item)}
                    onDownload={handleDownload}
                    onDelete={handleDelete}
                  />
                ))}
              </div>

              {pagination && pagination.total > 0 ? (
                <Pagination
                  current={page}
                  pageSize={PAGE_SIZE}
                  total={pagination.total}
                  onChange={setPage}
                />
              ) : null}
            </>
          )}
        </>
      )}

      <CreateReportModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        datasourceId={currentDatasourceId}
      />
      {detailReport ? (
        <Suspense fallback={null}>
          <ReportDetailModal open onClose={() => setDetailReport(null)} report={detailReport} />
        </Suspense>
      ) : null}
    </section>
  )
}
