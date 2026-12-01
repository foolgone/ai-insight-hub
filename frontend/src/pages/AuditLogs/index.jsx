import { useMemo, useState } from 'react'
import { LuDownload, LuEye, LuRefreshCw, LuShieldAlert } from 'react-icons/lu'
import { AsyncState } from '../../components/common/AsyncState'
import { PageHeader } from '../../components/common/PageHeader'
import { Badge } from '../../components/Badge'
import { Button } from '../../components/Button'
import { Empty } from '../../components/Empty'
import { Modal } from '../../components/Modal'
import { Pagination } from '../../components/Pagination'
import { Select } from '../../components/Select'
import { Table } from '../../components/Table'
import { listAllAuditLogs } from '../../api/auditLogs'
import { useAuditLogsQuery } from '../../hooks/useAuditLogs'
import { usePermissions } from '../../hooks/usePermissions'
import { triggerAuditLogsExport } from '../../lib/auditLogExport'
import { getErrorMessage } from '../../lib/errorMessages'
import { formatDateTime } from '../../lib/format'
import { notify } from '../../lib/toast'

const PAGE_SIZE = 20

const HIGH_RISK_ACTIONS = new Set([
  'tenant.cross_access',
  'data.delete',
  'data.export',
  'credential_configured',
  'credential_deleted',
  'credential.create',
  'credential.update',
  'credential.delete',
  'tenant.status.change',
  'run.recovered_stale',
])

const ACTION_OPTIONS = [
  { label: '全部动作', value: '' },
  { label: '跨租户访问 (tenant.cross_access)', value: 'tenant.cross_access' },
  { label: '数据删除 (data.delete)', value: 'data.delete' },
  { label: '凭据配置 (credential_configured)', value: 'credential_configured' },
  { label: '凭据删除 (credential_deleted)', value: 'credential_deleted' },
  { label: '超时 Run 回收 (run.recovered_stale)', value: 'run.recovered_stale' },
  { label: '登录成功 (login.success)', value: 'login.success' },
  { label: '取消任务 (task.cancel)', value: 'task.cancel' },
  { label: '重试任务 (task.retry)', value: 'task.retry' },
  { label: 'Outbox 清理 (audit.cleanup)', value: 'audit.cleanup' },
]

const RESOURCE_OPTIONS = [
  { label: '全部资源', value: '' },
  { label: '数据源 (datasource)', value: 'datasource' },
  { label: 'RAG 评测 (rag_evaluation_run)', value: 'rag_evaluation_run' },
  { label: '用户 (user)', value: 'user' },
  { label: '任务 (task)', value: 'task' },
  { label: 'LLM 凭据 (llm_credential)', value: 'llm_credential' },
  { label: 'ASR 凭据 (asr_credential)', value: 'asr_credential' },
  { label: '租户 (tenant)', value: 'tenant' },
  { label: '审计 Outbox (audit_outbox)', value: 'audit_outbox' },
]

function shortId(value) {
  if (!value) return '—'
  return String(value).slice(0, 8)
}

export default function AuditLogs() {
  const { isAdmin } = usePermissions()
  const [page, setPage] = useState(1)
  const [action, setAction] = useState('')
  const [resourceType, setResourceType] = useState('')
  const [detailRow, setDetailRow] = useState(null)
  const [exportBusy, setExportBusy] = useState(false)

  const handleExport = async format => {
    setExportBusy(true)
    try {
      const filters = {
        ...(action ? { action } : {}),
        ...(resourceType ? { resource_type: resourceType } : {}),
      }
      const all = await listAllAuditLogs(filters)
      if (!all.length) {
        notify.warning('当前筛选条件下没有可导出的审计日志')
        return
      }
      const filename = triggerAuditLogsExport({ items: all, filters, format })
      notify.success(`已导出 ${all.length} 条审计记录至 ${filename}`)
    } catch (err) {
      notify.error(getErrorMessage(err))
    } finally {
      setExportBusy(false)
    }
  }

  const params = useMemo(
    () => ({
      page,
      limit: PAGE_SIZE,
      ...(action ? { action } : {}),
      ...(resourceType ? { resource_type: resourceType } : {}),
    }),
    [page, action, resourceType]
  )

  const query = useAuditLogsQuery(params, { enabled: isAdmin })
  const items = query.data?.items || []
  const pagination = query.data?.pagination

  const columns = [
    {
      key: 'created_at',
      title: '时间',
      dataIndex: 'created_at',
      render: value => <span className="font-mono text-xs">{formatDateTime(value)}</span>,
    },
    {
      key: 'action',
      title: '动作',
      dataIndex: 'action',
      render: value => (
        <Badge variant={HIGH_RISK_ACTIONS.has(value) ? 'warning' : 'default'} size="sm">
          {value}
        </Badge>
      ),
    },
    {
      key: 'resource',
      title: '资源',
      dataIndex: 'resource_type',
      render: (value, row) => (
        <div className="text-xs">
          <span className="font-medium text-gray-900">{value}</span>
          {row.resource_id ? (
            <span className="ml-1.5 font-mono text-gray-400">{shortId(row.resource_id)}</span>
          ) : null}
        </div>
      ),
    },
    {
      key: 'user_id',
      title: '操作人',
      dataIndex: 'user_id',
      render: value => <span className="font-mono text-xs text-gray-600">{shortId(value)}</span>,
    },
    {
      key: 'ip_address',
      title: 'IP',
      dataIndex: 'ip_address',
      render: value => <span className="font-mono text-xs text-gray-500">{value || '—'}</span>,
    },
    {
      key: 'ops',
      title: '详情',
      render: (_, row) => (
        <Button
          size="sm"
          variant="ghost"
          icon={<LuEye className="h-3.5 w-3.5" />}
          onClick={() => setDetailRow(row)}
        >
          查看
        </Button>
      ),
    },
  ]

  if (!isAdmin) {
    return (
      <section className="space-y-6">
        <PageHeader
          index="10"
          eyebrow="Security & Governance"
          title="审计日志"
          description="仅租户管理员与平台管理员可查阅不可篡改审计记录。"
        />
        <div className="border border-gray-200 bg-white p-8">
          <Empty
            icon={<LuShieldAlert className="h-8 w-8 text-gray-400" />}
            title="权限不足"
            description="审计日志包含敏感治理信息，仅对租户管理员（tenant_admin）和平台管理员（platform_admin）开放。"
          />
        </div>
      </section>
    )
  }

  return (
    <section className="space-y-6">
      <PageHeader
        index="10"
        eyebrow="Security & Governance"
        title="审计日志"
        description="基于 append-only 数据库触发器与 Outbox 投递的租户操作审计记录（敏感字段已脱敏）。"
        actions={
          <>
            <Button
              variant="outline"
              disabled={exportBusy || items.length === 0}
              icon={<LuDownload className="h-4 w-4" />}
              onClick={() => handleExport('json')}
            >
              导出 JSON
            </Button>
            <Button
              variant="outline"
              disabled={exportBusy || items.length === 0}
              icon={<LuDownload className="h-4 w-4" />}
              onClick={() => handleExport('csv')}
            >
              导出 CSV
            </Button>
            <Button
              variant="outline"
              icon={<LuRefreshCw className="h-4 w-4" />}
              onClick={() => query.refetch()}
            >
              刷新
            </Button>
          </>
        }
      />

      <div className="flex flex-wrap items-center gap-3">
        <div className="w-60">
          <Select
            options={ACTION_OPTIONS}
            value={action}
            onChange={value => {
              setAction(value)
              setPage(1)
            }}
            ariaLabel="按动作筛选审计日志"
          />
        </div>
        <div className="w-52">
          <Select
            options={RESOURCE_OPTIONS}
            value={resourceType}
            onChange={value => {
              setResourceType(value)
              setPage(1)
            }}
            ariaLabel="按资源类型筛选审计日志"
          />
        </div>
        {action || resourceType ? (
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              setAction('')
              setResourceType('')
              setPage(1)
            }}
          >
            重置筛选
          </Button>
        ) : null}
        <p className="text-xs text-gray-500">共 {pagination?.total ?? 0} 条记录</p>
      </div>

      <AsyncState
        loading={query.isLoading}
        error={query.isError ? query.error : null}
        onRetry={() => query.refetch()}
      >
        {items.length === 0 ? (
          <Empty
            title="暂无审计记录"
            description="当前筛选条件下没有审计日志；高风险操作通过 Outbox 每 5 秒幂等投递。"
          />
        ) : (
          <Table columns={columns} dataSource={items} rowKey="id" caption="审计日志列表" />
        )}
      </AsyncState>

      {pagination && pagination.total > PAGE_SIZE ? (
        <Pagination
          current={pagination.page}
          pageSize={pagination.limit}
          total={pagination.total}
          onChange={nextPage => setPage(nextPage)}
        />
      ) : null}

      <Modal
        open={Boolean(detailRow)}
        onClose={() => setDetailRow(null)}
        title={detailRow ? `审计详情 · ${detailRow.action}` : '审计详情'}
      >
        {detailRow ? (
          <div className="space-y-3 text-xs">
            <div className="grid grid-cols-2 gap-2 border border-gray-100 bg-gray-50 p-3 font-mono">
              <div>
                <span className="text-gray-400">Event ID:</span> {detailRow.event_id || '—'}
              </div>
              <div>
                <span className="text-gray-400">Time:</span> {formatDateTime(detailRow.created_at)}
              </div>
              <div>
                <span className="text-gray-400">Resource:</span> {detailRow.resource_type} /{' '}
                {detailRow.resource_id || '—'}
              </div>
              <div>
                <span className="text-gray-400">User / IP:</span> {shortId(detailRow.user_id)} ·{' '}
                {detailRow.ip_address || '—'}
              </div>
            </div>
            {detailRow.before ? (
              <div>
                <p className="mb-1 font-medium text-gray-700">变更前 (before)</p>
                <pre className="max-h-40 overflow-auto rounded border border-gray-200 bg-gray-50 p-2 font-mono text-[11px]">
                  {JSON.stringify(detailRow.before, null, 2)}
                </pre>
              </div>
            ) : null}
            {detailRow.after ? (
              <div>
                <p className="mb-1 font-medium text-gray-700">变更后 (after)</p>
                <pre className="max-h-40 overflow-auto rounded border border-gray-200 bg-gray-50 p-2 font-mono text-[11px]">
                  {JSON.stringify(detailRow.after, null, 2)}
                </pre>
              </div>
            ) : null}
            <div>
              <p className="mb-1 font-medium text-gray-700">详情 (details)</p>
              <pre className="max-h-48 overflow-auto rounded border border-gray-200 bg-gray-50 p-2 font-mono text-[11px]">
                {JSON.stringify(detailRow.details || {}, null, 2)}
              </pre>
            </div>
          </div>
        ) : null}
      </Modal>
    </section>
  )
}
