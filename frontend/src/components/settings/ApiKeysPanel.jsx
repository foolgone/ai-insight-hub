import { useCallback, useEffect, useState } from 'react'
import { LuCheck, LuCopy, LuKeyRound, LuPlus, LuShieldAlert, LuTrash2 } from 'react-icons/lu'
import { createApiKey, listApiKeys, revokeApiKey } from '../../api/apiKeys'
import { Badge } from '../Badge'
import { Button } from '../Button'
import { Input } from '../Input'
import { getErrorMessage } from '../../lib/errorMessages'
import { notify } from '../../lib/toast'

const SCOPE_OPTIONS = [
  {
    value: 'rag:read',
    label: 'rag:read',
    desc: '查询 RAG 评测 Run、对比、整改清单与目标列表',
  },
  {
    value: 'rag:eval',
    label: 'rag:eval',
    desc: '发起 RAG 评测、回归门禁与 BYO-Traces 导入',
  },
  {
    value: 'dataset:read',
    label: 'dataset:read',
    desc: '读取 QA 数据集、版本与考题条目',
  },
  {
    value: 'obs:read',
    label: 'obs:read',
    desc: '只读查询 Agent 监控概览与链路 Trace',
  },
]

const EXPIRY_OPTIONS = [
  { value: '30', label: '30 天' },
  { value: '90', label: '90 天（推荐）' },
  { value: '180', label: '180 天' },
  { value: '365', label: '365 天' },
  { value: 'never', label: '永不过期' },
]

function formatDateTime(value) {
  if (!value) return '从未'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return String(value)
  return parsed.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function getKeyStatusMeta(item) {
  if (!item.is_active) {
    return { label: '已吊销', variant: 'default' }
  }
  if (item.expires_at && new Date(item.expires_at).getTime() <= Date.now()) {
    return { label: '已过期', variant: 'warning' }
  }
  return { label: '启用中', variant: 'success' }
}

export function ApiKeysPanel() {
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [revokingId, setRevokingId] = useState(null)

  const [name, setName] = useState('')
  const [scopes, setScopes] = useState(['rag:read', 'rag:eval'])
  const [expiry, setExpiry] = useState('90')
  const [formError, setFormError] = useState('')

  const [freshKey, setFreshKey] = useState(null)
  const [copied, setCopied] = useState(false)

  const loadKeys = useCallback(async () => {
    setLoading(true)
    try {
      const list = await listApiKeys()
      setItems(list)
    } catch (error) {
      notify.error(getErrorMessage(error))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadKeys()
  }, [loadKeys])

  const toggleScope = scopeValue => {
    setFormError('')
    setScopes(current =>
      current.includes(scopeValue)
        ? current.filter(item => item !== scopeValue)
        : [...current, scopeValue]
    )
  }

  const handleCreate = async event => {
    event.preventDefault()
    if (submitting) return
    const trimmed = name.trim()
    if (!trimmed) {
      setFormError('请输入密钥名称（例如：GitHub Actions 门禁）')
      return
    }
    if (scopes.length === 0) {
      setFormError('请至少选择一个最小权限 Scope')
      return
    }

    setSubmitting(true)
    setFormError('')
    try {
      const created = await createApiKey({
        name: trimmed,
        scopes,
        expires_in_days: expiry === 'never' ? null : Number(expiry),
      })
      setFreshKey(created)
      setCopied(false)
      setName('')
      notify.success('API 密钥创建成功，请立即复制保存明文')
      await loadKeys()
    } catch (error) {
      const message = getErrorMessage(error)
      setFormError(message)
      notify.error(message)
    } finally {
      setSubmitting(false)
    }
  }

  const handleCopyFreshKey = async () => {
    if (!freshKey?.raw_key) return
    try {
      await navigator.clipboard.writeText(freshKey.raw_key)
      setCopied(true)
      notify.success('已复制明文 API 密钥到剪贴板')
    } catch {
      notify.error('复制失败，请手动选中上方明文密钥复制')
    }
  }

  const handleRevoke = async item => {
    if (revokingId) return
    setRevokingId(item.id)
    try {
      await revokeApiKey(item.id)
      notify.success(`已吊销密钥「${item.name}」`)
      if (freshKey?.id === item.id) {
        setFreshKey(null)
      }
      await loadKeys()
    } catch (error) {
      notify.error(getErrorMessage(error))
    } finally {
      setRevokingId(null)
    }
  }

  return (
    <div className="space-y-6">
      <p className="text-xs leading-relaxed text-gray-500">
        用于 GitHub Actions / CI 流水线与命令行脚本接入（支持{' '}
        <code className="rounded bg-gray-100 px-1 py-0.5 font-mono text-[11px] text-gray-700">
          Authorization: Bearer aiih_live_...
        </code>{' '}
        或{' '}
        <code className="rounded bg-gray-100 px-1 py-0.5 font-mono text-[11px] text-gray-700">
          X-API-Key
        </code>
        ）。API 密钥遵循最小权限原则，无法访问账号管理、BYOK 模型密钥或签发新密钥。
      </p>

      {/* 一次性明文展示横幅 */}
      {freshKey ? (
        <div
          role="status"
          className="rounded-lg border border-amber-300 bg-amber-50/90 p-4 text-amber-950"
        >
          <div className="flex items-start gap-2">
            <LuShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold">
                密钥「{freshKey.name}」已生成 — 明文仅展示这一次
              </p>
              <p className="mt-0.5 text-xs text-amber-800">
                请立即复制并保存到 GitHub Secrets 或安全凭据库，关闭后无法再次查看。
              </p>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <code className="block max-w-full flex-1 overflow-x-auto rounded border border-amber-200 bg-white px-3 py-2 font-mono text-xs text-gray-900 select-all">
                  {freshKey.raw_key}
                </code>
                <Button type="button" size="sm" onClick={handleCopyFreshKey}>
                  {copied ? (
                    <>
                      <LuCheck className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                      已复制
                    </>
                  ) : (
                    <>
                      <LuCopy className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                      复制密钥
                    </>
                  )}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  onClick={() => setFreshKey(null)}
                >
                  已保存，关闭
                </Button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {/* 创建表单 */}
      <form
        onSubmit={handleCreate}
        noValidate
        className="space-y-4 rounded-lg border border-gray-200/80 bg-gray-50/60 p-4"
      >
        <div className="flex items-center gap-2 text-sm font-medium text-gray-900">
          <LuPlus className="h-4 w-4 text-primary-500" aria-hidden="true" />
          新建 CI/CD API 密钥
        </div>

        {formError ? (
          <div
            role="alert"
            className="rounded border border-error-200 bg-error-50 px-3 py-2 text-xs text-error-700"
          >
            {formError}
          </div>
        ) : null}

        <div className="grid gap-4 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <label htmlFor="api-key-name" className="mb-1 block text-xs font-medium text-gray-700">
              密钥名称
            </label>
            <Input
              id="api-key-name"
              value={name}
              onChange={value => {
                setName(value)
                setFormError('')
              }}
              placeholder="例如：GitHub Actions RAG 回归门禁"
              disabled={submitting}
            />
          </div>

          <div>
            <label
              htmlFor="api-key-expiry"
              className="mb-1 block text-xs font-medium text-gray-700"
            >
              有效期
            </label>
            <select
              id="api-key-expiry"
              value={expiry}
              onChange={event => setExpiry(event.target.value)}
              disabled={submitting}
              className="h-10 w-full rounded-md border border-gray-300 bg-white px-3 text-sm text-gray-900 focus:border-primary-500 focus:outline-none focus:ring-2 focus:ring-primary-500/20 disabled:opacity-60"
            >
              {EXPIRY_OPTIONS.map(opt => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div>
          <span className="mb-1.5 block text-xs font-medium text-gray-700">权限范围（Scopes）</span>
          <div className="grid gap-2 sm:grid-cols-2">
            {SCOPE_OPTIONS.map(option => {
              const checked = scopes.includes(option.value)
              return (
                <label
                  key={option.value}
                  className={`flex cursor-pointer items-start gap-2.5 rounded-md border px-3 py-2 transition-colors ${
                    checked
                      ? 'border-primary-300 bg-primary-50/50'
                      : 'border-gray-200 bg-white hover:border-gray-300'
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleScope(option.value)}
                    disabled={submitting}
                    className="mt-0.5 h-4 w-4 rounded border-gray-300 text-primary-600 focus:ring-primary-500"
                  />
                  <span className="min-w-0">
                    <span className="block font-mono text-xs font-semibold text-gray-900">
                      {option.label}
                    </span>
                    <span className="block text-[11px] text-gray-500">{option.desc}</span>
                  </span>
                </label>
              )
            })}
          </div>
        </div>

        <div>
          <Button type="submit" loading={submitting} disabled={submitting}>
            <LuKeyRound className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
            {submitting ? '创建中...' : '创建 API 密钥'}
          </Button>
        </div>
      </form>

      {/* 已有密钥列表 */}
      <div>
        <h3 className="mb-2.5 text-sm font-medium text-gray-900">已有密钥（{items.length}）</h3>

        {loading ? (
          <p className="rounded-lg border border-gray-100 bg-gray-50/60 px-4 py-6 text-center text-xs text-gray-500">
            正在加载 API 密钥...
          </p>
        ) : items.length === 0 ? (
          <p className="rounded-lg border border-dashed border-gray-200 px-4 py-6 text-center text-xs text-gray-500">
            尚未创建 API 密钥。创建后即可在 GitHub Actions 或本地 CLI 中自动触发 RAG 评测门禁。
          </p>
        ) : (
          <ul className="divide-y divide-gray-100 rounded-lg border border-gray-200/80 bg-white">
            {items.map(item => {
              const statusMeta = getKeyStatusMeta(item)
              const isRevoking = revokingId === item.id
              return (
                <li
                  key={item.id}
                  className="flex flex-wrap items-center justify-between gap-3 px-4 py-3.5"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-medium text-gray-900">{item.name}</span>
                      <Badge variant={statusMeta.variant} size="sm">
                        {statusMeta.label}
                      </Badge>
                      <code className="rounded bg-gray-100 px-1.5 py-0.5 font-mono text-[11px] text-gray-600">
                        {item.key_prefix}…
                      </code>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      {(item.scopes || []).map(scope => (
                        <span
                          key={scope}
                          className="rounded border border-gray-200 bg-gray-50 px-1.5 py-0.5 font-mono text-[10px] text-gray-600"
                        >
                          {scope}
                        </span>
                      ))}
                    </div>

                    <p className="text-[11px] text-gray-500">
                      调用 {item.usage_count ?? 0} 次 · 最近使用：
                      {formatDateTime(item.last_used_at)}
                      {' · '}
                      到期：{item.expires_at ? formatDateTime(item.expires_at) : '永不过期'}
                    </p>
                  </div>

                  {item.is_active ? (
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      loading={isRevoking}
                      disabled={Boolean(revokingId)}
                      onClick={() => handleRevoke(item)}
                    >
                      <LuTrash2 className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                      吊销
                    </Button>
                  ) : null}
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </div>
  )
}
