import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { LuPlus } from 'react-icons/lu'
import { AsyncState } from '../../components/common/AsyncState'
import { PageLoading } from '../../components/common/PageLoading'
import { PageHeader } from '../../components/common/PageHeader'
import { Button } from '../../components/Button'
import { Empty } from '../../components/Empty'
import { CreateDatasetModal } from '../../components/qaDataset/CreateDatasetModal'
import { CreateVersionModal } from '../../components/qaDataset/CreateVersionModal'
import { EditItemModal } from '../../components/qaDataset/EditItemModal'
import { GenerateDraftModal } from '../../components/qaDataset/GenerateDraftModal'
import { ImportItemsModal } from '../../components/qaDataset/ImportItemsModal'
import { PublishVersionModal } from '../../components/qaDataset/PublishVersionModal'
import {
  archiveQaDatasetVersion,
  deleteQaDataset,
  deleteQaDatasetItem,
  deleteQaDatasetVersion,
  listAllQaDatasetItems,
} from '../../api/qaDatasets'
import { triggerQaDatasetExport } from '../../lib/qaDatasetExport'
import {
  qaDatasetKeys,
  useQaDatasetItemsQuery,
  useQaDatasetQuery,
  useQaDatasetStatsQuery,
  useQaDatasetsQuery,
} from '../../hooks/useQaDatasets'
import { usePermissions } from '../../hooks/usePermissions'
import { getErrorMessage } from '../../lib/errorMessages'
import { notify } from '../../lib/toast'
import { DatasetSidebar } from './components/DatasetSidebar'
import { VersionItemsPanel } from './components/VersionItemsPanel'
import { VersionListSection } from './components/VersionListSection'

const PAGE_SIZE = 20
const ITEM_PAGE_SIZE = 10

export default function QaDatasets() {
  const { canWrite } = usePermissions()
  const queryClient = useQueryClient()
  const navigate = useNavigate()

  const [page, setPage] = useState(1)
  const [keywordInput, setKeywordInput] = useState('')
  const [keyword, setKeyword] = useState('')
  const [selectedId, setSelectedId] = useState(null)
  const [selectedVersionId, setSelectedVersionId] = useState(null)
  const [itemPage, setItemPage] = useState(1)
  const [itemKeywordInput, setItemKeywordInput] = useState('')
  const [itemKeyword, setItemKeyword] = useState('')
  const [itemSplit, setItemSplit] = useState('')
  const [itemCategory, setItemCategory] = useState('')
  const [exportBusy, setExportBusy] = useState(false)

  const [createDatasetOpen, setCreateDatasetOpen] = useState(false)
  const [createVersionOpen, setCreateVersionOpen] = useState(false)
  const [importOpen, setImportOpen] = useState(false)
  const [generateDraftOpen, setGenerateDraftOpen] = useState(false)
  const [publishTarget, setPublishTarget] = useState(null)
  const [editItem, setEditItem] = useState(null)

  const listParams = useMemo(
    () => ({ page, limit: PAGE_SIZE, ...(keyword ? { keyword } : {}) }),
    [page, keyword]
  )
  const listQuery = useQaDatasetsQuery(listParams)
  const datasets = useMemo(() => listQuery.data?.items ?? [], [listQuery.data])
  const listPagination = listQuery.data?.pagination
  const totalPages = Math.max(1, Math.ceil((listPagination?.total ?? 0) / PAGE_SIZE))

  const detailQuery = useQaDatasetQuery(selectedId)
  const versions = useMemo(() => detailQuery.data?.versions ?? [], [detailQuery.data])
  const selectedVersion = versions.find(version => version.id === selectedVersionId) || null
  const syncedDatasets = useMemo(() => {
    const detail = detailQuery.data
    if (!detail?.id) return datasets
    const latestVersion = detail.versions?.[0] || null
    return datasets.map(dataset =>
      dataset.id === detail.id
        ? {
            ...dataset,
            latest_version: latestVersion,
            updated_at: detail.updated_at || dataset.updated_at,
          }
        : dataset
    )
  }, [datasets, detailQuery.data])

  const statsQuery = useQaDatasetStatsQuery(selectedId, selectedVersionId)
  const itemsQuery = useQaDatasetItemsQuery(selectedId, selectedVersionId, {
    page: itemPage,
    limit: ITEM_PAGE_SIZE,
    ...(itemKeyword ? { keyword: itemKeyword } : {}),
    ...(itemSplit ? { split: itemSplit } : {}),
    ...(itemCategory ? { category: itemCategory } : {}),
  })
  const items = useMemo(() => itemsQuery.data?.items ?? [], [itemsQuery.data])
  const itemsPagination = itemsQuery.data?.pagination

  const categoryOptions = useMemo(() => {
    const counts = statsQuery.data?.category_counts || {}
    return [
      { label: '全部分类', value: '' },
      ...Object.keys(counts).map(cat => ({ label: `${cat} (${counts[cat]})`, value: cat })),
    ]
  }, [statsQuery.data])

  const handleExportVersion = async format => {
    if (!selectedId || !selectedVersionId || !selectedVersion) return
    setExportBusy(true)
    try {
      const allItems = await listAllQaDatasetItems(selectedId, selectedVersionId, {
        ...(itemKeyword ? { keyword: itemKeyword } : {}),
        ...(itemSplit ? { split: itemSplit } : {}),
        ...(itemCategory ? { category: itemCategory } : {}),
      })
      if (!allItems.length) {
        notify.warning('当前筛选条件下没有可导出的条目')
        return
      }
      const filename = triggerQaDatasetExport({
        dataset: detailQuery.data,
        version: selectedVersion,
        items: allItems,
        format,
      })
      notify.success(`已导出 ${allItems.length} 条样本至 ${filename}`)
    } catch (err) {
      notify.error(getErrorMessage(err))
    } finally {
      setExportBusy(false)
    }
  }

  useEffect(() => {
    if (selectedId || !datasets.length) return
    setSelectedId(datasets[0].id)
  }, [datasets, selectedId])

  useEffect(() => {
    setSelectedVersionId(null)
    setItemPage(1)
    setItemKeywordInput('')
    setItemKeyword('')
    setItemSplit('')
    setItemCategory('')
  }, [selectedId])

  useEffect(() => {
    if (!versions.length) {
      if (selectedVersionId) setSelectedVersionId(null)
      return
    }
    if (!versions.some(version => version.id === selectedVersionId)) {
      setSelectedVersionId(versions[0].id)
    }
  }, [versions, selectedVersionId])

  const refreshSelected = async () => {
    await Promise.all([detailQuery.refetch(), statsQuery.refetch(), itemsQuery.refetch()])
  }

  const handleDatasetCreated = async created => {
    setKeyword('')
    setKeywordInput('')
    setPage(1)
    setSelectedId(created.id)
    queryClient.invalidateQueries({ queryKey: qaDatasetKeys.all })
    notify.success(`已创建数据集「${created.name}」`)
  }

  const handleSelectDataset = nextId => {
    setSelectedId(nextId)
    if (nextId) {
      queryClient.invalidateQueries({ queryKey: qaDatasetKeys.detail(nextId) })
    }
  }

  const handleVersionCreated = async created => {
    await Promise.all([
      detailQuery.refetch(),
      queryClient.invalidateQueries({ queryKey: qaDatasetKeys.all }),
    ])
    setSelectedVersionId(created.id)
    setItemPage(1)
    notify.success(`已创建草稿版本 v${created.version}`)
  }

  const handleImported = async result => {
    await refreshSelected()
    notify.success(`已导入 ${result.imported} 条；当前版本 ${result.version_item_count} 条`)
  }

  const handleDraftGenerated = async result => {
    await refreshSelected()
    const extra = result.skipped_duplicates ? `，跳过重复 ${result.skipped_duplicates} 条` : ''
    notify.success(
      `已生成 ${result.generated} 条草稿${extra}；当前版本 ${result.version_item_count} 条`
    )
  }

  const handlePublished = async published => {
    await Promise.all([
      detailQuery.refetch(),
      statsQuery.refetch(),
      queryClient.invalidateQueries({ queryKey: qaDatasetKeys.all }),
    ])
    notify.success(`v${published.version} 已发布，发布后不可修改`)
  }

  const handleItemSaved = async () => {
    await Promise.all([itemsQuery.refetch(), statsQuery.refetch(), detailQuery.refetch()])
    notify.success('条目已更新')
  }

  const qaDatasetActionError = err => {
    if (err?.code === 'QA_DATASET_IMMUTABLE' && err?.message) {
      return err.message
    }
    return getErrorMessage(err)
  }

  const handleDeleteItem = async item => {
    try {
      await deleteQaDatasetItem(selectedId, selectedVersionId, item.id)
      await Promise.all([itemsQuery.refetch(), statsQuery.refetch(), detailQuery.refetch()])
      notify.success(`已删除条目 ${item.item_key}`)
    } catch (err) {
      notify.error(qaDatasetActionError(err))
    }
  }

  const handleArchiveVersion = async version => {
    try {
      const archived = await archiveQaDatasetVersion(selectedId, version.id)
      await Promise.all([
        detailQuery.refetch(),
        statsQuery.refetch(),
        queryClient.invalidateQueries({ queryKey: qaDatasetKeys.all }),
      ])
      notify.success(`v${archived.version} 已归档，不可再发起新评测`)
    } catch (err) {
      notify.error(qaDatasetActionError(err))
    }
  }

  const handleDeleteVersion = async version => {
    try {
      await deleteQaDatasetVersion(selectedId, version.id)
      setSelectedVersionId(null)
      setItemPage(1)
      await Promise.all([
        detailQuery.refetch(),
        queryClient.invalidateQueries({ queryKey: qaDatasetKeys.all }),
      ])
      notify.success(`已删除草稿版本 v${version.version}`)
    } catch (err) {
      notify.error(qaDatasetActionError(err))
    }
  }

  const handleDeleteDataset = async dataset => {
    try {
      await deleteQaDataset(dataset.id)
      const nextId = datasets.find(item => item.id !== dataset.id)?.id || null
      setSelectedId(nextId)
      setSelectedVersionId(null)
      setItemPage(1)
      queryClient.removeQueries({ queryKey: qaDatasetKeys.detail(dataset.id) })
      await queryClient.invalidateQueries({ queryKey: qaDatasetKeys.all })
      notify.success(`已删除数据集「${dataset.name}」`)
    } catch (err) {
      notify.error(qaDatasetActionError(err))
    }
  }

  const handleSearch = event => {
    event.preventDefault()
    setKeyword(keywordInput.trim())
    setPage(1)
  }

  return (
    <section>
      <PageHeader
        index="06"
        eyebrow="QA Datasets"
        title="QA 数据集"
        description="自建评测集：创建数据集、维护草稿版本、导入/校验条目、发布后发起 RAG 评测。"
        actions={
          canWrite ? (
            <Button
              icon={<LuPlus className="h-4 w-4" />}
              onClick={() => setCreateDatasetOpen(true)}
            >
              新建数据集
            </Button>
          ) : null
        }
      />

      <div className="mt-4 grid gap-4 lg:grid-cols-[340px_minmax(0,1fr)]">
        <DatasetSidebar
          keywordInput={keywordInput}
          onKeywordInputChange={setKeywordInput}
          onSearch={handleSearch}
          onRefresh={() => listQuery.refetch()}
          isLoading={listQuery.isLoading}
          isError={listQuery.isError}
          error={listQuery.error}
          datasets={syncedDatasets}
          selectedId={selectedId}
          onSelect={handleSelectDataset}
          canWrite={canWrite}
          onCreateDataset={() => setCreateDatasetOpen(true)}
          pagination={listPagination}
          page={page}
          pageSize={PAGE_SIZE}
          totalPages={totalPages}
          onPageChange={setPage}
        />

        <main className="min-w-0 border border-gray-200 bg-white">
          {!selectedId ? (
            <div className="p-6">
              <Empty title="选择一个数据集" description="左侧选择数据集后查看版本与条目" />
            </div>
          ) : detailQuery.isLoading ? (
            <PageLoading
              variant="list"
              hideHeader
              label="正在加载数据集..."
              onRetry={() => detailQuery.refetch()}
            />
          ) : detailQuery.isError ? (
            <div className="p-4">
              <AsyncState error={detailQuery.error} onRetry={() => detailQuery.refetch()} />
            </div>
          ) : detailQuery.data ? (
            <div className="p-4">
              <VersionListSection
                dataset={detailQuery.data}
                versions={versions}
                selectedVersionId={selectedVersionId}
                canWrite={canWrite}
                onCreateVersion={() => setCreateVersionOpen(true)}
                onDeleteDataset={handleDeleteDataset}
                onSelectVersion={versionId => {
                  setSelectedVersionId(versionId)
                  setItemPage(1)
                }}
              />

              {selectedVersion ? (
                <VersionItemsPanel
                  selectedVersion={selectedVersion}
                  canWrite={canWrite}
                  stats={statsQuery.data}
                  items={items}
                  itemsPagination={itemsPagination}
                  itemsLoading={itemsQuery.isLoading}
                  itemsError={itemsQuery.isError}
                  itemsErrorObj={itemsQuery.error}
                  onRetryItems={() => itemsQuery.refetch()}
                  itemPage={itemPage}
                  itemPageSize={ITEM_PAGE_SIZE}
                  onItemPageChange={setItemPage}
                  itemKeywordInput={itemKeywordInput}
                  onItemKeywordInputChange={setItemKeywordInput}
                  itemKeyword={itemKeyword}
                  itemSplit={itemSplit}
                  itemCategory={itemCategory}
                  categoryOptions={categoryOptions}
                  onApplyKeyword={() => {
                    setItemKeyword(itemKeywordInput.trim())
                    setItemPage(1)
                  }}
                  onSplitChange={value => {
                    setItemSplit(value)
                    setItemPage(1)
                  }}
                  onCategoryChange={value => {
                    setItemCategory(value)
                    setItemPage(1)
                  }}
                  onResetFilters={() => {
                    setItemKeywordInput('')
                    setItemKeyword('')
                    setItemSplit('')
                    setItemCategory('')
                    setItemPage(1)
                  }}
                  exportBusy={exportBusy}
                  onGenerateDraft={() => setGenerateDraftOpen(true)}
                  onImport={() => setImportOpen(true)}
                  onPublish={() => setPublishTarget(selectedVersion)}
                  onDeleteVersion={handleDeleteVersion}
                  onStartEvaluation={() =>
                    navigate(
                      `/rag-evaluations?action=create&dataset_id=${selectedId}&dataset_version_id=${selectedVersion.id}`
                    )
                  }
                  onArchiveVersion={handleArchiveVersion}
                  onExport={handleExportVersion}
                  onRefresh={refreshSelected}
                  onEditItem={setEditItem}
                  onDeleteItem={handleDeleteItem}
                />
              ) : null}
            </div>
          ) : null}
        </main>
      </div>

      <CreateDatasetModal
        open={createDatasetOpen}
        onClose={() => setCreateDatasetOpen(false)}
        onCreated={handleDatasetCreated}
      />
      <CreateVersionModal
        open={createVersionOpen}
        onClose={() => setCreateVersionOpen(false)}
        dataset={detailQuery.data}
        versions={versions}
        onCreated={handleVersionCreated}
      />
      <ImportItemsModal
        open={importOpen}
        onClose={() => setImportOpen(false)}
        datasetId={selectedId}
        version={selectedVersion}
        onImported={handleImported}
      />
      <GenerateDraftModal
        open={generateDraftOpen}
        onClose={() => setGenerateDraftOpen(false)}
        datasetId={selectedId}
        version={selectedVersion}
        onGenerated={handleDraftGenerated}
      />
      <PublishVersionModal
        open={Boolean(publishTarget)}
        onClose={() => setPublishTarget(null)}
        datasetId={selectedId}
        version={publishTarget}
        onPublished={handlePublished}
      />
      <EditItemModal
        open={Boolean(editItem)}
        onClose={() => setEditItem(null)}
        datasetId={selectedId}
        versionId={selectedVersionId}
        item={editItem}
        onSaved={handleItemSaved}
      />
    </section>
  )
}
