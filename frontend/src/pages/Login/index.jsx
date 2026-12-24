import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { AuthShell } from '../../components/auth/AuthShell'
import { OAuthButtons } from '../../components/auth/OAuthButtons'
import { useOAuthProviders } from '../../hooks/useOAuthProviders'
import { Button } from '../../components/Button'
import { Checkbox } from '../../components/Checkbox'
import { Input } from '../../components/Input'
import { useAuth } from '../../hooks/useAuth'
import { DEMO_ACCOUNT, isDemoMode } from '../../lib/demoAccount'
import { getErrorMessage } from '../../lib/errorMessages'
import { notify } from '../../lib/toast'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export default function Login() {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const { login } = useAuth()
  const { providers, loading: loadingProviders } = useOAuthProviders()
  const demoEnabled = isDemoMode()

  const [form, setForm] = useState({ email: '', password: '' })
  const [remember, setRemember] = useState(false)
  const [errors, setErrors] = useState({})
  const [submitting, setSubmitting] = useState(false)

  const prefillDemo = () => {
    setForm({ email: DEMO_ACCOUNT.email, password: DEMO_ACCOUNT.password })
    setErrors({})
  }

  const updateField = (field, value) => {
    setForm(current => ({ ...current, [field]: value }))
    setErrors(current => ({ ...current, [field]: undefined, form: undefined }))
  }

  const validate = () => {
    const nextErrors = {}
    if (!form.email.trim()) nextErrors.email = '请输入邮箱'
    else if (!EMAIL_PATTERN.test(form.email.trim())) nextErrors.email = '邮箱格式不正确'
    if (!form.password) nextErrors.password = '请输入密码'
    setErrors(nextErrors)
    return Object.keys(nextErrors).length === 0
  }

  const handleSubmit = async event => {
    event.preventDefault()
    if (submitting || !validate()) return

    setSubmitting(true)
    try {
      await login({ email: form.email.trim(), password: form.password, remember })
      notify.success('登录成功')
      const returnUrl = searchParams.get('returnUrl')
      const isSafeReturnUrl =
        typeof returnUrl === 'string' &&
        returnUrl.startsWith('/') &&
        !returnUrl.startsWith('//') &&
        !returnUrl.startsWith('/\\')
      const target = isSafeReturnUrl ? returnUrl : '/dashboard'
      navigate(target, { replace: true })
    } catch (error) {
      const message = getErrorMessage(error)
      setErrors({ form: message })
      notify.error(message)
    } finally {
      setSubmitting(false)
    }
  }

  const subtitle =
    loadingProviders || providers.length > 0
      ? '使用邮箱密码或第三方账号进入工作台。'
      : '使用邮箱和密码进入工作台。'

  return (
    <AuthShell eyebrow="Sign in / 登录" title="欢迎回来" subtitle={subtitle}>
      <form onSubmit={handleSubmit} noValidate className="mt-7 space-y-5">
        {errors.form ? (
          <div
            role="alert"
            className="rounded-lg border border-error-200 bg-error-50 px-3.5 py-2.5 text-sm text-error-700"
          >
            {errors.form}
          </div>
        ) : null}

        <div>
          <label htmlFor="login-email" className="mb-1.5 block text-xs font-medium text-gray-700">
            邮箱
          </label>
          <Input
            id="login-email"
            type="email"
            value={form.email}
            onChange={value => updateField('email', value)}
            placeholder="you@example.com"
            error={errors.email}
            disabled={submitting}
            autoComplete="email"
          />
        </div>

        <div>
          <label
            htmlFor="login-password"
            className="mb-1.5 block text-xs font-medium text-gray-700"
          >
            密码
          </label>
          <Input
            id="login-password"
            type="password"
            value={form.password}
            onChange={value => updateField('password', value)}
            placeholder="请输入密码"
            error={errors.password}
            disabled={submitting}
            autoComplete="current-password"
          />
        </div>

        <div>
          <div className="flex items-center justify-between gap-2">
            <Checkbox
              label="记住我"
              checked={remember}
              onCheckedChange={checked => setRemember(checked === true)}
              disabled={submitting}
            />
            <Link
              to="/forgot-password"
              className="text-xs font-medium text-gray-600 underline-offset-4 transition-colors hover:text-primary-600 hover:underline"
            >
              忘记密码？
            </Link>
          </div>
          <p className="mt-1.5 text-xs text-gray-600">7 天内免重登，公共设备请勿勾选</p>
        </div>

        <Button type="submit" fullWidth size="lg" loading={submitting} disabled={submitting}>
          {submitting ? '登录中...' : '登录'}
        </Button>
      </form>

      <OAuthButtons actionLabel="登录" providers={providers} loading={loadingProviders} />

      <p className="mt-6 text-center text-sm text-gray-600">
        还没有账号？{' '}
        <Link to="/register" className="font-medium text-primary-700 underline underline-offset-4">
          立即注册
        </Link>
      </p>

      {demoEnabled ? (
        <div className="mt-6 rounded-xl border border-warning-200 bg-warning-50/70 p-4">
          <p className="text-xs font-semibold text-warning-900">演示环境 · 数据可能定期清空</p>
          <p className="mt-1 text-xs leading-relaxed text-warning-800">
            演示账号数据与个人账号隔离，仅用于功能体验，请勿上传敏感或正式业务数据。
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="mt-3"
            onClick={prefillDemo}
            disabled={submitting}
          >
            一键填入演示账号
          </Button>
        </div>
      ) : null}
    </AuthShell>
  )
}
