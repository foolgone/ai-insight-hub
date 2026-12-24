import { LuFileText, LuPlus, LuRefreshCw } from 'react-icons/lu'
import { AsyncState } from '../../../components/common/AsyncState'
import { PageLoading } from '../../../components/common/PageLoading'
import { Button } from '../../../components/Button'
import { Empty } from '../../../components/Empty'
import { Input } from '../../../components/Input'
import { Pagination } from '../../../components/Pagination'
import { formatDateTime } from '../../../lib/format'
import { sourceBadge, versionBadge } from './badges'

export function DatasetSidebar({
  keywordInput,
  onKeywordInputChange,
  onSearch,
  onRefresh,
  isLoading,
  isError,
  error,
  datasets,
  selectedId,
  onSelect,
  canWrite,
  onCreateDataset,
  pagination,
  page,
  pageSize,
  totalPages,
  onPageChange,
}) {
  return (
    <aside className="border border-gray-200 bg-white">
      <form onSubmit={onSearch} className="flex items-center gap-2 border-b border-gray-100 p-3">
        <Input
          type="search"
          value={keywordInput}
          onChange={onKeywordInputChange}
          placeholder="搜索数据集名称"
          aria-label="搜索数据集名称"
        />
        <Button type="submit" size="sm" variant="outline">
          搜索
        </Button>
        <Button
          size="sm"
          variant="ghost"
          aria-label="刷新数据集列表"
          onClick={onRefresh}
          icon={<LuRefreshCw className="h-4 w-4" />}
        />
      </form>

      {isLoading ? (
        <div className="p-4">
          <PageLoading label="正在加载数据集..." />
        </div>
      ) : isError ? (
        <div className="p-4">
          <AsyncState error={error} onRetry={onRefresh} />
        </div>
      ) : datasets.length === 0 ? (
        <div className="p-4">
          <Empty
            icon={<LuFileText className="h-6 w-6" />}
            title="还没有 QA 数据集"
            description="创建数据集并导入条目后，即可发起 RAG 评测"
            action={
              canWrite ? (
                <Button size="sm" icon={<LuPlus className="h-4 w-4" />} onClick={onCreateDataset}>
                  新建数据集
                </Button>
              ) : null
            }
          />
        </div>
      ) : (
        <div className="divide-y divide-gray-100">
          {datasets.map(dataset => {
            const active = dataset.id === selectedId
            return (
              <button
                key={dataset.id}
                type="button"
                onClick={() => onSelect(dataset.id)}
                aria-current={active ? 'true' : undefined}
                className={`block w-full px-3 py-3 text-left transition-colors ${
                  active ? 'bg-gray-50' : 'hover:bg-gray-50'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="truncate text-sm font-medium text-gray-900">{dataset.name}</span>
                  {sourceBadge(dataset.source_type)}
                </div>
                <p className="mt-1 truncate text-xs text-gray-500">
                  {dataset.description || '暂无描述'}
                </p>
                {dataset.latest_version ? (
                  <div className="mt-1.5 flex items-center gap-1.5">
                    <span className="font-mono text-xs font-medium text-gray-700">
                      最新 v{dataset.latest_version.version}
                    </span>
                    {versionBadge(dataset.latest_version.status)}
                  </div>
                ) : null}
                <p className="mt-1 text-[11px] text-gray-400">
                  更新 {formatDateTime(dataset.updated_at)}
                </p>
              </button>
            )
          })}
        </div>
      )}

      {pagination && pagination.total > pageSize ? (
        <div className="border-t border-gray-100 p-3">
          <Pagination
            current={page}
            pageSize={pageSize}
            total={pagination.total}
            onChange={nextPage => onPageChange(Math.min(totalPages, Math.max(1, nextPage)))}
          />
        </div>
      ) : null}
    </aside>
  )
}
