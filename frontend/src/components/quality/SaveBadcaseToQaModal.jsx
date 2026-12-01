import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button } from '../Button'
import { Input } from '../Input'
import { Modal } from '../Modal'
import { Select } from '../Select'
import { Textarea } from '../Textarea'
import { importQaDatasetItems } from '../../api/qaDatasets'
import { qaDatasetKeys, useQaDatasetQuery, useQaDatasetsQuery } from '../../hooks/useQaDatasets'
import { getErrorMessage } from '../../lib/errorMessages'
import { notify } from '../../lib/toast'

/**
 * 将质检 Badcase 一键沉淀到指定 QA 数据集的草稿版本。
 * @param {{
 *   open: boolean,
 *   onClose: () => void,
 *   question: string,
 *   referenceAnswer: string,
 * }} props
 */
export function SaveBadcaseToQaModal({ open, onClose, question = '', referenceAnswer = '' }) {
  const queryClient = useQueryClient()
  const datasetsQuery = useQaDatasetsQuery({ page: 1, limit: 100 }, { enabled: open })
  const importMutation = useMutation({
    mutationFn: ({ datasetId: targetDatasetId, versionId: targetVersionId, items }) =>
      importQaDatasetItems(targetDatasetId, targetVersionId, items),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: qaDatasetKeys.all })
    },
  })

  const [datasetId, setDatasetId] = useState('')
  const [versionId, setVersionId] = useState('')
  const [editedQuestion, setEditedQuestion] = useState(question)
  const [editedAnswer, setEditedAnswer] = useState(referenceAnswer)
  const [category, setCategory] = useState('badcase')
  const [error, setError] = useState('')

  const datasetDetailQuery = useQaDatasetQuery(datasetId, { enabled: open && Boolean(datasetId) })

  const datasets = useMemo(() => datasetsQuery.data?.items || [], [datasetsQuery.data])
  const datasetOptions = useMemo(
    () => datasets.map(item => ({ label: item.name, value: item.id })),
    [datasets]
  )

  const draftVersions = useMemo(() => {
    const detailVersions = datasetDetailQuery.data?.versions
    const fallbackVersions = datasets.find(item => item.id === datasetId)?.versions
    const allVersions = Array.isArray(detailVersions) ? detailVersions : fallbackVersions || []
    return allVersions.filter(v => v.status === 'draft')
  }, [datasetDetailQuery.data, datasets, datasetId])

  const versionOptions = useMemo(
    () =>
      draftVersions.map(v => ({
        label: `v${v.version ?? v.version_number}（草稿 · ${v.item_count ?? 0} 条）`,
        value: v.id,
      })),
    [draftVersions]
  )

  useEffect(() => {
    if (!open) return
    setEditedQuestion(question)
    setEditedAnswer(referenceAnswer)
    setCategory('badcase')
    setError('')
    const firstDataset = datasets[0]?.id || ''
    setDatasetId(current => (datasets.some(d => d.id === current) ? current : firstDataset))
  }, [open, question, referenceAnswer, datasets])

  useEffect(() => {
    if (!open) return
    const firstDraft = draftVersions[0]?.id || ''
    setVersionId(current => (draftVersions.some(v => v.id === current) ? current : firstDraft))
  }, [open, draftVersions])

  const handleSubmit = async () => {
    if (!datasetId || !versionId) {
      setError('请选择包含草稿版本的 QA 数据集')
      return
    }
    if (!editedQuestion.trim()) {
      setError('问题不能为空')
      return
    }
    try {
      const itemKey = `BADCASE-${Date.now().toString(36).toUpperCase()}`
      await importMutation.mutateAsync({
        datasetId,
        versionId,
        items: [
          {
            item_key: itemKey,
            query: editedQuestion.trim(),
            gold_answer: editedAnswer.trim() || '（待补充标准答案）',
            category: category.trim() || 'badcase',
            source: 'quality_badcase',
            split: 'test',
          },
        ],
      })
      notify.success('已加入 QA 数据集草稿版本')
      onClose()
    } catch (err) {
      setError(getErrorMessage(err))
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="将 Badcase 加入 QA 数据集"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={importMutation.isPending}>
            取消
          </Button>
          <Button
            onClick={handleSubmit}
            loading={importMutation.isPending}
            disabled={importMutation.isPending || !datasetId || !versionId}
          >
            确认加入
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {error ? (
          <div
            role="alert"
            className="rounded border border-error-200 bg-error-50 px-3 py-2 text-sm text-error-700"
          >
            {error}
          </div>
        ) : null}

        {datasetsQuery.isLoading ? (
          <p className="text-sm text-gray-500">正在加载 QA 数据集...</p>
        ) : datasetOptions.length === 0 ? (
          <div className="rounded border border-warning-200 bg-warning-50 p-3 text-sm text-warning-800">
            <p>当前还没有 QA 数据集，请先创建一个数据集并新建草稿版本。</p>
            <Link
              to="/qa-datasets"
              onClick={onClose}
              className="mt-2 inline-flex h-8 items-center rounded border border-gray-300 bg-white px-3 text-xs text-gray-700 hover:bg-gray-50"
            >
              前往 QA 数据集
            </Link>
          </div>
        ) : (
          <>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <span className="mb-1 block text-xs font-medium text-gray-700">目标数据集</span>
                <Select
                  options={datasetOptions}
                  value={datasetId}
                  onChange={setDatasetId}
                  placeholder="请选择数据集"
                  ariaLabel="目标数据集"
                />
              </div>
              <div>
                <span className="mb-1 block text-xs font-medium text-gray-700">草稿版本</span>
                {versionOptions.length > 0 ? (
                  <Select
                    options={versionOptions}
                    value={versionId}
                    onChange={setVersionId}
                    placeholder="请选择草稿版本"
                    ariaLabel="草稿版本"
                  />
                ) : (
                  <p className="rounded border border-warning-200 bg-warning-50 px-2.5 py-2 text-xs text-warning-700">
                    该数据集暂无草稿版本，请先在 QA 数据集页新建草稿。
                  </p>
                )}
              </div>
            </div>

            <div>
              <label
                htmlFor="qa-badcase-question"
                className="mb-1 block text-xs font-medium text-gray-700"
              >
                评测问题
              </label>
              <Textarea
                id="qa-badcase-question"
                rows={2}
                value={editedQuestion}
                onChange={setEditedQuestion}
              />
            </div>

            <div>
              <label
                htmlFor="qa-badcase-answer"
                className="mb-1 block text-xs font-medium text-gray-700"
              >
                参考答案（可修订为标准话术）
              </label>
              <Textarea
                id="qa-badcase-answer"
                rows={3}
                value={editedAnswer}
                onChange={setEditedAnswer}
              />
            </div>

            <div>
              <label
                htmlFor="qa-badcase-category"
                className="mb-1 block text-xs font-medium text-gray-700"
              >
                分类标签
              </label>
              <Input id="qa-badcase-category" value={category} onChange={setCategory} />
            </div>
          </>
        )}
      </div>
    </Modal>
  )
}
