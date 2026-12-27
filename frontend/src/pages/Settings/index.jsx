import { useCallback, useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  LuCheck,
  LuKey,
  LuKeyRound,
  LuLink2,
  LuMail,
  LuMic,
  LuShield,
  LuSparkles,
  LuUnlink,
} from 'react-icons/lu'
import {
  createOAuthBindUrl,
  fetchAccountIdentities,
  fetchOAuthProviders,
  setOrChangePassword,
  unbindOAuthIdentity,
} from '../../api/auth'
import { AsrKeyPanel } from '../../components/APIKeyModal/AsrKeyPanel'
import { LlmKeyPanel } from '../../components/APIKeyModal/LlmKeyPanel'
import { CopilotSettingsPanel } from '../../components/copilot/CopilotSettingsPanel'
import { ApiKeysPanel } from '../../components/settings/ApiKeysPanel'
import { Button } from '../../components/Button'
import { Input } from '../../components/Input'
import { Tabs } from '../../components/Tabs'
import { PageLoading } from '../../components/common/PageLoading'
import { PageHeader } from '../../components/common/PageHeader'
import { AsyncState } from '../../components/common/AsyncState'
import { useAuth } from '../../hooks/useAuth'
import { useCredentialStatusQuery } from '../../hooks/useLlmCredential'
import { isDemoUser } from '../../lib/demoAccount'
import { getErrorMessage } from '../../lib/errorMessages'
import { validatePassword } from '../../lib/passwordRules'
import { notify } from '../../lib/toast'

const PROVIDER_DISPLAY = {
  github: 'GitHub',
}

export default function Settings() {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const { user } = useAuth()
  const { data: credentialStatus } = useCredentialStatusQuery({ enabled: Boolean(user) })
  const showCredentialsTab = credentialStatus?.byok_enabled !== false
  const showApiKeysTab = user?.role !== 'viewer'
  const tabParam = searchParams.get('tab')
  const activeTab =
    tabParam === 'copilot'
      ? 'copilot'
      : showApiKeysTab && tabParam === 'api-keys'
        ? 'api-keys'
        : showCredentialsTab && tabParam === 'credentials'
          ? 'credentials'
          : 'account'

  const handleTabChange = nextTab => {
    if (nextTab === 'credentials' || nextTab === 'copilot' || nextTab === 'api-keys') {
      setSearchParams({ tab: nextTab }, { replace: true })
    } else {
      setSearchParams({}, { replace: true })
    }
  }

  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [account, setAccount] = useState(null)
  const [providers, setProviders] = useState([])
  const [busyProvider, setBusyProvider] = useState(null)

  const [passwordForm, setPasswordForm] = useState({
    current_password: '',
    new_password: '',
    confirmPassword: '',
  })
  const [passwordErrors, setPasswordErrors] = useState({})
  const [savingPassword, setSavingPassword] = useState(false)

  const loadData = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      const [identityData, providerData] = await Promise.all([
        fetchAccountIdentities(),
        fetchOAuthProviders().catch(() => ({ providers: [] })),
      ])
      setAccount(identityData)
      setProviders(providerData?.providers || [])
    } catch (error) {
      setLoadError(error)
      notify.error(getErrorMessage(error))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadData()
  }, [loadData])

  useEffect(() => {
    const bindResult = searchParams.get('oauth_bind')
    const provider = searchParams.get('provider')
    if (bindResult === 'success') {
      const label = PROVIDER_DISPLAY[provider] || provider || '第三方账号'
      notify.success(`已成功绑定 ${label}`)
      navigate('/settings', { replace: true })
    }
  }, [searchParams, navigate])

  const handleBind = async provider => {
    setBusyProvider(provider)
    try {
      const { authorize_url } = await createOAuthBindUrl(provider)
      window.location.assign(authorize_url)
    } catch (error) {
      notify.error(getErrorMessage(error))
      setBusyProvider(null)
    }
  }

  const handleUnbind = async provider => {
    setBusyProvider(provider)
    try {
      await unbindOAuthIdentity(provider)
      const label = PROVIDER_DISPLAY[provider] || provider
      notify.success(`已解绑 ${label}`)
      await loadData()
    } catch (error) {
      notify.error(getErrorMessage(error))
    } finally {
      setBusyProvider(null)
    }
  }

  const updatePasswordField = (field, value) => {
    setPasswordForm(current => ({ ...current, [field]: value }))
    setPasswordErrors(current => ({ ...current, [field]: undefined, form: undefined }))
  }

  const handlePasswordSubmit = async event => {
    event.preventDefault()
    if (savingPassword) return

    const hasPassword = Boolean(account?.has_password)
    const nextErrors = {}
    if (hasPassword && !passwordForm.current_password) {
      nextErrors.current_password = '请输入当前密码'
    }
    const passwordError = validatePassword(passwordForm.new_password, { fieldLabel: '新密码' })
    if (passwordError) {
      nextErrors.new_password = passwordError
    }
    if (!passwordForm.confirmPassword) {
      nextErrors.confirmPassword = '请再次输入新密码'
    } else if (passwordForm.confirmPassword !== passwordForm.new_password) {
      nextErrors.confirmPassword = '两次输入的密码不一致'
    }

    if (Object.keys(nextErrors).length > 0) {
      setPasswordErrors(nextErrors)
      return
    }

    setSavingPassword(true)
    try {
      await setOrChangePassword({
        current_password: hasPassword ? passwordForm.current_password : undefined,
        new_password: passwordForm.new_password,
      })
      notify.success(hasPassword ? '密码修改成功' : '密码设置成功')
      setPasswordForm({ current_password: '', new_password: '', confirmPassword: '' })
      setPasswordErrors({})
      await loadData()
    } catch (error) {
      const message = getErrorMessage(error)
      setPasswordErrors({ form: message })
      notify.error(message)
    } finally {
      setSavingPassword(false)
    }
  }

  if (loading && !account) {
    return <PageLoading variant="form" label="正在加载账号安全信息..." onRetry={loadData} />
  }

  if (loadError && !account) {
    return <AsyncState error={loadError} onRetry={loadData} />
  }

  const identities = account?.identities || []
  const boundByProvider = new Map(identities.map(item => [item.provider, item]))
  const hasPassword = Boolean(account?.has_password)
  const canUnbindLastIdentity = hasPassword || identities.length > 1

  // 合并「已启用的 provider」和「用户历史绑定的 provider」
  const allProviderKeys = Array.from(
    new Set([...providers.map(p => p.provider), ...identities.map(i => i.provider)])
  )
  const providerNameMap = new Map(providers.map(p => [p.provider, p.name]))

  const tabItems = [
    { key: 'account', label: '账号与安全' },
    ...(showCredentialsTab ? [{ key: 'credentials', label: '模型与语音凭据' }] : []),
    ...(showApiKeysTab ? [{ key: 'api-keys', label: 'API 密钥（CI/CD）' }] : []),
    { key: 'copilot', label: 'AI 助手配置' },
  ]

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageHeader
        index="10"
        eyebrow="Settings"
        title="账号与设置"
        description="统一管理您的账号安全、第三方登录绑定，以及模型与语音转写凭据。"
      />

      <Tabs items={tabItems} value={activeTab} onChange={handleTabChange} />

      {activeTab === 'copilot' ? (
        <section className="rounded-xl border border-gray-200/80 bg-white p-6 shadow-sm">
          <div className="mb-4 flex items-center gap-2 text-gray-900">
            <LuSparkles className="h-4 w-4 text-primary-500" aria-hidden="true" />
            <h2 className="font-display text-base font-semibold">平台 AI 助手配置</h2>
          </div>
          <CopilotSettingsPanel />
        </section>
      ) : activeTab === 'api-keys' ? (
        <section className="rounded-xl border border-gray-200/80 bg-white p-6 shadow-sm">
          <div className="mb-4 flex items-center gap-2 text-gray-900">
            <LuKeyRound className="h-4 w-4 text-primary-500" aria-hidden="true" />
            <h2 className="font-display text-base font-semibold">API 密钥（CI/CD）</h2>
          </div>
          <ApiKeysPanel />
        </section>
      ) : activeTab === 'credentials' ? (
        <div className="space-y-6">
          <section className="rounded-xl border border-gray-200/80 bg-white p-6 shadow-sm">
            <div className="mb-4 flex items-center gap-2 text-gray-900">
              <LuKey className="h-4 w-4 text-primary-500" aria-hidden="true" />
              <h2 className="font-display text-base font-semibold">模型 API Key（OpenAI 兼容）</h2>
            </div>
            <LlmKeyPanel isDemo={isDemoUser(user)} />
          </section>

          <section className="rounded-xl border border-gray-200/80 bg-white p-6 shadow-sm">
            <div className="mb-4 flex items-center gap-2 text-gray-900">
              <LuMic className="h-4 w-4 text-primary-500" aria-hidden="true" />
              <h2 className="font-display text-base font-semibold">语音转写（ASR）</h2>
            </div>
            <AsrKeyPanel />
          </section>
        </div>
      ) : (
        <div className="space-y-6">
          {/* 账号概览 */}
          <section className="rounded-xl border border-gray-200/80 bg-white p-6 shadow-sm">
            <div className="flex items-center gap-2 text-gray-900">
              <LuMail className="h-4 w-4 text-primary-500" aria-hidden="true" />
              <h2 className="font-display text-base font-semibold">基本资料</h2>
            </div>

            <dl className="mt-4 grid gap-4 sm:grid-cols-2">
              <div className="rounded-lg border border-gray-100 bg-gray-50/70 px-4 py-3">
                <dt className="text-xs font-medium text-gray-500">昵称</dt>
                <dd className="mt-1 text-sm font-medium text-gray-900">
                  {user?.name || account?.email || '—'}
                </dd>
              </div>
              <div className="rounded-lg border border-gray-100 bg-gray-50/70 px-4 py-3">
                <dt className="text-xs font-medium text-gray-500">邮箱</dt>
                <dd className="mt-1 flex items-center gap-2 text-sm font-medium text-gray-900">
                  <span className="truncate">{account?.email || user?.email || '未绑定邮箱'}</span>
                  {account?.is_verified ? (
                    <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-success-200 bg-success-50 px-2 py-0.5 text-[11px] font-medium text-success-700">
                      <LuCheck className="h-3 w-3" aria-hidden="true" />
                      已验证
                    </span>
                  ) : null}
                </dd>
              </div>
            </dl>
          </section>

          {/* 第三方账号绑定 */}
          <section className="rounded-xl border border-gray-200/80 bg-white p-6 shadow-sm">
            <div className="flex items-center gap-2 text-gray-900">
              <LuShield className="h-4 w-4 text-primary-500" aria-hidden="true" />
              <h2 className="font-display text-base font-semibold">第三方账号绑定</h2>
            </div>
            <p className="mt-1 text-xs text-gray-500">
              绑定第三方账号后，可使用该账号一键登录当前工作台。
            </p>

            {allProviderKeys.length === 0 ? (
              <p className="mt-4 border border-dashed border-gray-200 px-4 py-6 text-center text-sm text-gray-500">
                当前环境未启用第三方 OAuth 登录方式。
              </p>
            ) : (
              <ul className="mt-4 divide-y divide-gray-100 border border-gray-100">
                {allProviderKeys.map(providerKey => {
                  const bound = boundByProvider.get(providerKey)
                  const label =
                    providerNameMap.get(providerKey) || PROVIDER_DISPLAY[providerKey] || providerKey
                  const isBusy = busyProvider === providerKey
                  const disableUnbind = !canUnbindLastIdentity || isBusy

                  return (
                    <li
                      key={providerKey}
                      className="flex flex-wrap items-center justify-between gap-4 px-4 py-3.5"
                    >
                      <div>
                        <p className="text-sm font-medium text-gray-900">{label}</p>
                        {bound ? (
                          <p className="mt-0.5 font-mono text-xs text-gray-500">
                            已绑定：
                            {bound.provider_username || bound.provider_email || '已关联账号'}
                          </p>
                        ) : (
                          <p className="mt-0.5 text-xs text-gray-400">未绑定</p>
                        )}
                      </div>

                      {bound ? (
                        <div className="flex items-center gap-3">
                          {!canUnbindLastIdentity ? (
                            <span className="text-xs text-amber-700">
                              请先设置密码后再解绑唯一登录方式
                            </span>
                          ) : null}
                          <Button
                            type="button"
                            variant="secondary"
                            size="sm"
                            disabled={disableUnbind}
                            loading={isBusy}
                            onClick={() => handleUnbind(providerKey)}
                          >
                            <LuUnlink className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                            解绑
                          </Button>
                        </div>
                      ) : (
                        <Button
                          type="button"
                          variant="secondary"
                          size="sm"
                          disabled={isBusy}
                          loading={isBusy}
                          onClick={() => handleBind(providerKey)}
                        >
                          <LuLink2 className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                          绑定 {label}
                        </Button>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}
          </section>

          {/* 密码设置 / 修改 */}
          <section className="rounded-xl border border-gray-200/80 bg-white p-6 shadow-sm">
            <div className="flex items-center gap-2 text-gray-900">
              <LuKeyRound className="h-4 w-4 text-primary-500" aria-hidden="true" />
              <h2 className="font-display text-base font-semibold">
                {hasPassword ? '修改密码' : '设置登录密码'}
              </h2>
            </div>
            <p className="mt-1 text-xs text-gray-500">
              {hasPassword
                ? '定期更新密码有助于保障账号安全。'
                : '您当前通过第三方账号注册，尚未设置密码。设置后可使用邮箱密码登录，也可安全解绑第三方账号。'}
            </p>

            <form onSubmit={handlePasswordSubmit} noValidate className="mt-5 max-w-md space-y-4">
              {passwordErrors.form ? (
                <div
                  role="alert"
                  className="border border-error-200 bg-error-50 px-3 py-2 text-sm text-error-700"
                >
                  {passwordErrors.form}
                </div>
              ) : null}

              {hasPassword ? (
                <div>
                  <label
                    htmlFor="settings-current-password"
                    className="mb-1.5 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
                  >
                    当前密码
                  </label>
                  <Input
                    id="settings-current-password"
                    type="password"
                    value={passwordForm.current_password}
                    onChange={value => updatePasswordField('current_password', value)}
                    placeholder="请输入当前密码"
                    error={passwordErrors.current_password}
                    disabled={savingPassword}
                    autoComplete="current-password"
                  />
                </div>
              ) : null}

              <div>
                <label
                  htmlFor="settings-new-password"
                  className="mb-1.5 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
                >
                  新密码
                </label>
                <Input
                  id="settings-new-password"
                  type="password"
                  value={passwordForm.new_password}
                  onChange={value => updatePasswordField('new_password', value)}
                  placeholder="至少 8 位字符"
                  error={passwordErrors.new_password}
                  disabled={savingPassword}
                  autoComplete="new-password"
                />
              </div>

              <div>
                <label
                  htmlFor="settings-confirm-password"
                  className="mb-1.5 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
                >
                  确认新密码
                </label>
                <Input
                  id="settings-confirm-password"
                  type="password"
                  value={passwordForm.confirmPassword}
                  onChange={value => updatePasswordField('confirmPassword', value)}
                  placeholder="再次输入新密码"
                  error={passwordErrors.confirmPassword}
                  disabled={savingPassword}
                  autoComplete="new-password"
                />
              </div>

              <Button type="submit" loading={savingPassword} disabled={savingPassword}>
                {savingPassword ? '保存中...' : hasPassword ? '更新密码' : '设置密码'}
              </Button>
            </form>
          </section>
        </div>
      )}
    </div>
  )
}
