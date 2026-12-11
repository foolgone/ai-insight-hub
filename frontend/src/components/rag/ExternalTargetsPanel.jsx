import { useMemo, useState } from 'react'
import { LuFlaskConical, LuPencil, LuPlus, LuRefreshCw, LuTrash2 } from 'react-icons/lu'
import { AsyncState } from '../common/AsyncState'
import { Badge } from '../Badge'
import { Button } from '../Button'
import { Empty } from '../Empty'
import { Popconfirm } from '../Popconfirm'
import { Select } from '../Select'
import { Table } from '../Table'
import { RagTargetModal } from './RagTargetModal'
import { useDeleteRagTarget, useRagTargetsQuery, useTestRagTarget } from '../../hooks/useRagTargets'
import { getErrorMessage } from '../../lib/errorMessages'
import { formatDateTime } from '../../lib/format'
import { targetCapabilityMeta } from '../../lib/ragEvaluation'

const ENV_FILTER_OPTIONS = [
  { label: '全部环境', value: '' },
  { label: '预发（staging）', value: 'staging' },
  { label: '生产（production）', value: 'production' },
  { label: '开发（dev）', value: 'dev' },
]

/**
 * 第三方外部 RAG 被测目标管理面板（Phase 4 2B）。
 */
export function ExternalTargetsPanel({ canWrite = true }) {
  const [envFilter, setEnvFilter] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [editingTarget, setEditingTarget] = useState(null)
  const [notice, setNotice] = useState('')
  const [errorMessage, setErrorMessage] = useState('')
  const [testingId, setTestingId] = useState('')

  const params = useMemo(
    () => ({ page: 1, limit: 50, ...(envFilter ? { env_tag: envFilter } : {}) }),
    [envFilter]
  )
  const query = useRagTargetsQuery(params)
  const deleteMutation = useDeleteRagTarget()
  const testMutation = useTestRagTarget()

  const items = query.data?.items || []

  const handleTest = async target => {
    setNotice('')
    setErrorMessage('')
    setTestingId(target.id)
    try {
      const res = await testMutation.mutateAsync({ targetId: target.id, payload: {} })
      const cap = targetCapabilityMeta(res.detected_capability).label
      if (res.ok) {
        setNotice(
          `目标「${target.name}」试跑成功（${res.latency_ms} ms，引用 ${res.context_count} 条，定性：${cap}）。`
        )
      } else {
        setErrorMessage(`目标「${target.name}」试跑失败：${res.error_message || '未知错误'}`)
      }
    } catch (err) {
      setErrorMessage(getErrorMessage(err))
    } finally {
      setTestingId('')
    }
  }

  const handleDelete = async target => {
    setNotice('')
    setErrorMessage('')
    try {
      await deleteMutation.mutateAsync(target.id)
      setNotice(`已删除被测目标「${target.name}」。`)
    } catch (err) {
      setErrorMessage(getErrorMessage(err))
    }
  }

  const columns = [
    {
      key: 'name',
      title: '目标系统',
      dataIndex: 'name',
      render: (value, record) => (
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <p className="truncate font-medium text-gray-900">{value}</p>
            <Badge variant="default" size="sm">
              {record.env_tag}
            </Badge>
          </div>
          <p className="mt-0.5 truncate font-mono text-[11px] text-gray-500">
            {record.endpoint_url}
          </p>
        </div>
      ),
    },
    {
      key: 'protocol',
      title: '协议模板',
      render: (_, record) => (
        <div className="text-xs text-gray-700">
          <p>{record.preset_type}</p>
          <p className="text-[11px] uppercase text-gray-400">{record.response_format}</p>
        </div>
      ),
    },
    {
      key: 'capability',
      title: '黑盒 / 灰盒探测',
      dataIndex: 'detected_capability',
      render: (value, record) => {
        const meta = targetCapabilityMeta(value)
        return (
          <div className="space-y-1">
            <Badge variant={meta.variant} size="sm">
              {meta.label}
            </Badge>
            <p className="text-[11px] text-gray-400">
              {record.last_tested_at
                ? `最近试跑 ${formatDateTime(record.last_tested_at)}`
                : '尚未试跑'}
            </p>
          </div>
        )
      },
    },
    {
      key: 'actions',
      title: '操作',
      render: (_, record) => (
        <div className="flex flex-wrap items-center gap-2">
          {canWrite ? (
            <>
              <Button
                size="sm"
                variant="outline"
                loading={testingId === record.id}
                icon={<LuFlaskConical className="h-3.5 w-3.5" />}
                onClick={() => handleTest(record)}
              >
                试跑
              </Button>
              <Button
                size="sm"
                variant="outline"
                icon={<LuPencil className="h-3.5 w-3.5" />}
                onClick={() => {
                  setEditingTarget(record)
                  setModalOpen(true)
                }}
              >
                编辑
              </Button>
              <Popconfirm
                title={`确认删除「${record.name}」？`}
                description="已运行评测历史保留 target_snapshot 快照，删除后无法再用该配置发起新评测。"
                okText="确认删除"
                onConfirm={() => handleDelete(record)}
              >
                <Button size="sm" variant="outline" icon={<LuTrash2 className="h-3.5 w-3.5" />}>
                  删除
                </Button>
              </Popconfirm>
            </>
          ) : (
            <span className="text-xs text-gray-400">只读</span>
          )}
        </div>
      ),
    },
  ]

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="w-44">
            <Select
              ariaLabel="按环境筛选目标"
              options={ENV_FILTER_OPTIONS}
              value={envFilter}
              onChange={setEnvFilter}
            />
          </div>
          <Button
            variant="outline"
            size="sm"
            icon={<LuRefreshCw className="h-3.5 w-3.5" />}
            onClick={() => query.refetch()}
          >
            刷新
          </Button>
        </div>
        {canWrite ? (
          <Button
            icon={<LuPlus className="h-4 w-4" />}
            onClick={() => {
              setEditingTarget(null)
              setModalOpen(true)
            }}
          >
            新建被测目标
          </Button>
        ) : null}
      </div>

      {notice ? (
        <p
          role="status"
          className="rounded border border-success-500/30 bg-success-50 p-3 text-sm text-success-700"
        >
          {notice}
        </p>
      ) : null}

      {errorMessage ? (
        <p
          role="alert"
          className="rounded border border-error-500/30 bg-error-50 p-3 text-sm text-error-700"
        >
          {errorMessage}
        </p>
      ) : null}

      <AsyncState
        loading={query.isLoading}
        error={query.isError ? query.error : null}
        onRetry={() => query.refetch()}
      >
        {items.length === 0 ? (
          <Empty
            title="还没有接入外部 RAG 被测系统"
            description="配置 Dify / FastGPT / 自定义 HTTP 接口并试跑探测后，即可用固定考卷对第三方系统发起体检。"
            action={
              canWrite ? (
                <Button
                  icon={<LuPlus className="h-4 w-4" />}
                  onClick={() => {
                    setEditingTarget(null)
                    setModalOpen(true)
                  }}
                >
                  新建被测目标
                </Button>
              ) : null
            }
          />
        ) : (
          <Table columns={columns} dataSource={items} rowKey="id" caption="外部 RAG 被测目标列表" />
        )}
      </AsyncState>

      <RagTargetModal
        open={modalOpen}
        onClose={() => {
          setModalOpen(false)
          setEditingTarget(null)
        }}
        target={editingTarget}
        onSaved={saved => {
          setNotice(
            editingTarget
              ? `已更新被测目标「${saved?.name || editingTarget.name}」。`
              : `已创建被测目标「${saved?.name || ''}」。`
          )
        }}
      />
    </div>
  )
}
