import {
  LuArchive,
  LuDownload,
  LuFlaskConical,
  LuPencil,
  LuRefreshCw,
  LuSend,
  LuSparkles,
  LuTrash2,
  LuUpload,
} from 'react-icons/lu'
import { AsyncState } from '../../../components/common/AsyncState'
import { PageLoading } from '../../../components/common/PageLoading'
import { Badge } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { Empty } from '../../../components/Empty'
import { Input } from '../../../components/Input'
import { Pagination } from '../../../components/Pagination'
import { Popconfirm } from '../../../components/Popconfirm'
import { Select } from '../../../components/Select'
import { Table } from '../../../components/Table'
import { SPLIT_LABELS, percent, versionBadge } from './badges'

export function VersionItemsPanel({
  selectedVersion,
  canWrite,
  stats,
  items,
  itemsPagination,
  itemsLoading,
  itemsError,
  itemsErrorObj,
  onRetryItems,
  itemPage,
  itemPageSize,
  onItemPageChange,
  itemKeywordInput,
  onItemKeywordInputChange,
  itemKeyword,
  itemSplit,
  itemCategory,
  categoryOptions,
  onApplyKeyword,
  onSplitChange,
  onCategoryChange,
  onResetFilters,
  exportBusy,
  onGenerateDraft,
  onImport,
  onPublish,
  onDeleteVersion,
  onStartEvaluation,
  onArchiveVersion,
  onExport,
  onRefresh,
  onEditItem,
  onDeleteItem,
}) {
  const itemColumns = [
    {
      key: 'item_key',
      title: 'Key',
      dataIndex: 'item_key',
      width: 120,
      render: value => <span className="font-mono text-xs text-gray-700">{value}</span>,
    },
    {
      key: 'query',
      title: 'Query',
      dataIndex: 'query',
      render: value => <p className="max-w-[360px] truncate text-sm text-gray-900">{value}</p>,
    },
    {
      key: 'split',
      title: 'Split',
      dataIndex: 'split',
      width: 80,
      render: value => (
        <span className="font-mono text-[11px]">{SPLIT_LABELS[value] || value}</span>
      ),
    },
    {
      key: 'category',
      title: '分类',
      dataIndex: 'category',
      width: 100,
      render: value => value || '—',
    },
    {
      key: 'evidence',
      title: '证据',
      render: (_, record) => `${(record.gold_evidence || []).length} 条`,
    },
    {
      key: 'actions',
      title: '操作',
      width: 110,
      render: (_, record) =>
        canWrite && selectedVersion?.status === 'draft' ? (
          <div className="flex items-center gap-1">
            <Button
              size="sm"
              variant="ghost"
              aria-label={`编辑 ${record.item_key}`}
              onClick={() => onEditItem(record)}
              icon={<LuPencil className="h-3.5 w-3.5" />}
            />
            <Popconfirm
              title="删除该条目？"
              description={`${record.item_key} 删除后不可恢复。`}
              onConfirm={() => onDeleteItem(record)}
              okText="删除"
            >
              <Button
                size="sm"
                variant="ghost"
                aria-label={`删除 ${record.item_key}`}
                icon={<LuTrash2 className="h-3.5 w-3.5" />}
              />
            </Popconfirm>
          </div>
        ) : (
          <span className="text-xs text-gray-400">只读</span>
        ),
    },
  ]

  return (
    <div className="mt-5 border-t border-gray-200 pt-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold text-gray-900">版本 v{selectedVersion.version}</h3>
          {versionBadge(selectedVersion.status)}
          {selectedVersion.status === 'published' ? (
            <span className="text-xs text-gray-500">已发布 · 不可变</span>
          ) : selectedVersion.status === 'archived' ? (
            <span className="text-xs text-gray-500">已归档 · 历史保留</span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canWrite && selectedVersion.status === 'draft' ? (
            <>
              <Button
                size="sm"
                variant="outline"
                icon={<LuSparkles className="h-4 w-4" />}
                onClick={onGenerateDraft}
              >
                自动生成草稿
              </Button>
              <Button
                size="sm"
                variant="outline"
                icon={<LuUpload className="h-4 w-4" />}
                onClick={onImport}
              >
                导入 JSON
              </Button>
              <Button
                size="sm"
                icon={<LuSend className="h-4 w-4" />}
                disabled={selectedVersion.item_count === 0}
                onClick={onPublish}
              >
                发布版本
              </Button>
              <Popconfirm
                title={`确认删除草稿版本 v${selectedVersion.version}？`}
                description="将永久删除该草稿版本及其全部条目，操作不可恢复。"
                okText="确认删除"
                onConfirm={() => onDeleteVersion(selectedVersion)}
              >
                <Button size="sm" variant="outline" icon={<LuTrash2 className="h-4 w-4" />}>
                  删除草稿
                </Button>
              </Popconfirm>
            </>
          ) : null}
          {canWrite && selectedVersion.status === 'published' ? (
            <>
              <Button
                size="sm"
                icon={<LuFlaskConical className="h-4 w-4" />}
                onClick={onStartEvaluation}
              >
                发起评测
              </Button>
              <Popconfirm
                title={`确认归档版本 v${selectedVersion.version}？`}
                description="归档后不可再发起新评测，历史评测记录与条目快照会完整保留。"
                okText="确认归档"
                onConfirm={() => onArchiveVersion(selectedVersion)}
              >
                <Button size="sm" variant="outline" icon={<LuArchive className="h-4 w-4" />}>
                  归档版本
                </Button>
              </Popconfirm>
            </>
          ) : null}
          {selectedVersion.item_count > 0 ? (
            <>
              <Button
                size="sm"
                variant="outline"
                disabled={exportBusy}
                icon={<LuDownload className="h-4 w-4" />}
                onClick={() => onExport('json')}
              >
                导出 JSON
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={exportBusy}
                icon={<LuDownload className="h-4 w-4" />}
                onClick={() => onExport('csv')}
              >
                导出 CSV
              </Button>
            </>
          ) : null}
          <Button
            size="sm"
            variant="ghost"
            aria-label="刷新版本数据"
            onClick={onRefresh}
            icon={<LuRefreshCw className="h-4 w-4" />}
          />
        </div>
      </div>

      <div className="mt-3 grid gap-2 sm:grid-cols-3">
        <div className="border border-gray-100 bg-gray-50 px-3 py-2">
          <p className="text-[11px] text-gray-500">条目</p>
          <p className="text-lg font-semibold text-gray-900">
            {stats?.item_count ?? selectedVersion.item_count}
          </p>
        </div>
        <div className="border border-gray-100 bg-gray-50 px-3 py-2">
          <p className="text-[11px] text-gray-500">Split</p>
          <p className="font-mono text-xs text-gray-900">
            train {stats?.split_counts?.train ?? 0} · valid {stats?.split_counts?.valid ?? 0} · test{' '}
            {stats?.split_counts?.test ?? 0}
          </p>
        </div>
        <div className="border border-gray-100 bg-gray-50 px-3 py-2">
          <p className="text-[11px] text-gray-500">证据覆盖</p>
          <p className="text-lg font-semibold text-gray-900">
            {stats?.evidence ? percent(stats.evidence.coverage_rate) : '—'}
          </p>
        </div>
      </div>

      {stats?.category_counts && Object.keys(stats.category_counts).length ? (
        <div className="mt-2 flex flex-wrap gap-1">
          {Object.entries(stats.category_counts).map(([category, count]) => (
            <Badge key={category} size="sm" variant="default">
              {category} {count}
            </Badge>
          ))}
        </div>
      ) : null}

      <div className="mt-4">
        {selectedVersion.item_count > 0 ? (
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <div className="min-w-[180px] flex-1">
              <Input
                value={itemKeywordInput}
                onChange={onItemKeywordInputChange}
                onKeyDown={e => {
                  if (e.key === 'Enter') {
                    onApplyKeyword()
                  }
                }}
                placeholder="检索问题 / 标准答案 / item_key..."
                aria-label="检索条目关键词"
              />
            </div>
            <div className="w-32">
              <Select
                options={[
                  { label: '全部 Split', value: '' },
                  { label: 'train', value: 'train' },
                  { label: 'valid', value: 'valid' },
                  { label: 'test', value: 'test' },
                ]}
                value={itemSplit}
                onChange={onSplitChange}
                ariaLabel="按 Split 筛选条目"
              />
            </div>
            {categoryOptions.length > 1 ? (
              <div className="w-40">
                <Select
                  options={categoryOptions}
                  value={itemCategory}
                  onChange={onCategoryChange}
                  ariaLabel="按分类筛选条目"
                />
              </div>
            ) : null}
            <Button size="sm" variant="outline" onClick={onApplyKeyword}>
              检索
            </Button>
            {itemKeyword || itemSplit || itemCategory ? (
              <Button size="sm" variant="ghost" onClick={onResetFilters}>
                重置
              </Button>
            ) : null}
          </div>
        ) : null}

        {itemsLoading ? (
          <PageLoading label="正在加载条目..." />
        ) : itemsError ? (
          <AsyncState error={itemsErrorObj} onRetry={onRetryItems} />
        ) : items.length === 0 ? (
          <Empty
            title="该版本还没有条目"
            description={
              selectedVersion.status === 'draft' ? '导入 JSON 后即可发布版本' : '已发布版本没有条目'
            }
            action={
              canWrite && selectedVersion.status === 'draft' ? (
                <Button size="sm" icon={<LuUpload className="h-4 w-4" />} onClick={onImport}>
                  导入 JSON
                </Button>
              ) : null
            }
          />
        ) : (
          <>
            <Table
              caption="数据集条目"
              columns={itemColumns}
              dataSource={items}
              rowKey="id"
              emptyText="暂无条目"
            />
            {itemsPagination && itemsPagination.total > itemPageSize ? (
              <Pagination
                className="mt-3"
                current={itemPage}
                pageSize={itemPageSize}
                total={itemsPagination.total}
                onChange={nextPage => onItemPageChange(Math.max(1, nextPage))}
              />
            ) : null}
          </>
        )}
      </div>
    </div>
  )
}
