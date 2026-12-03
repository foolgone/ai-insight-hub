import { LuChevronRight, LuPlus, LuTrash2 } from 'react-icons/lu'
import { Button } from '../../../components/Button'
import { Empty } from '../../../components/Empty'
import { Popconfirm } from '../../../components/Popconfirm'
import { formatDateTime } from '../../../lib/format'
import { sourceBadge, versionBadge } from './badges'

export function VersionListSection({
  dataset,
  versions,
  selectedVersionId,
  canWrite,
  onCreateVersion,
  onDeleteDataset,
  onSelectVersion,
}) {
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="truncate text-xl font-semibold text-gray-900">{dataset.name}</h2>
            {sourceBadge(dataset.source_type)}
          </div>
          <p className="mt-1 text-sm text-gray-600">{dataset.description || '暂无描述'}</p>
          <p className="mt-1 text-[11px] text-gray-400">
            创建 {formatDateTime(dataset.created_at)} · 更新 {formatDateTime(dataset.updated_at)}
          </p>
        </div>
        {canWrite ? (
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              icon={<LuPlus className="h-4 w-4" />}
              onClick={onCreateVersion}
            >
              新建版本
            </Button>
            <Popconfirm
              title={`确认删除数据集「${dataset.name}」？`}
              description="将删除该数据集及其全部版本与条目；若已被评测记录引用则会拒绝删除，请改用版本归档。"
              okText="确认删除"
              onConfirm={() => onDeleteDataset(dataset)}
            >
              <Button size="sm" variant="outline" icon={<LuTrash2 className="h-4 w-4" />}>
                删除数据集
              </Button>
            </Popconfirm>
          </div>
        ) : null}
      </div>

      <div className="mt-5">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-gray-900">版本</h3>
          <span className="text-xs text-gray-400">{versions.length} 个</span>
        </div>
        {versions.length === 0 ? (
          <div className="mt-3">
            <Empty
              title="还没有版本"
              description="创建草稿版本后导入条目"
              action={
                canWrite ? (
                  <Button size="sm" icon={<LuPlus className="h-4 w-4" />} onClick={onCreateVersion}>
                    新建草稿
                  </Button>
                ) : null
              }
            />
          </div>
        ) : (
          <div className="mt-2 divide-y divide-gray-100 border border-gray-200">
            {versions.map(version => {
              const active = version.id === selectedVersionId
              return (
                <button
                  key={version.id}
                  type="button"
                  onClick={() => onSelectVersion(version.id)}
                  aria-current={active ? 'true' : undefined}
                  className={`flex w-full flex-wrap items-center gap-3 px-3 py-2 text-left ${
                    active ? 'bg-gray-50' : 'hover:bg-gray-50'
                  }`}
                >
                  <span className="font-mono text-sm text-gray-900">v{version.version}</span>
                  {versionBadge(version.status)}
                  <span className="text-xs text-gray-500">{version.item_count} 条</span>
                  <span className="min-w-0 flex-1 truncate text-xs text-gray-500">
                    {version.note || '—'}
                  </span>
                  <span className="text-[11px] text-gray-400">
                    {formatDateTime(version.published_at || version.created_at)}
                  </span>
                  <LuChevronRight className="h-4 w-4 text-gray-400" aria-hidden="true" />
                </button>
              )
            })}
          </div>
        )}
      </div>
    </>
  )
}
