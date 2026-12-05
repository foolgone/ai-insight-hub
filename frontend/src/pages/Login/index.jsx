import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { AuthShell } from '../../components/auth/AuthShell'
import { OAuthButtons } from '../../components/auth/OAuthButtons'
import { Button } from '../../components/Button'
import { Checkbox } from '../../components/Checkbox'
import { Input } from '../../components/Input'
import { useAuth } from '../../hooks/useAuth'
import { DEMO_ACCOUNT } from '../../lib/demoAccount'
import { getErrorMessage } from '../../lib/errorMessages'
import { notify } from '../../lib/toast'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export default function Login() {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const { login } = useAuth()

  const [form, setForm] = useState({ email: '', password: '' })
  const [remember, setRemember] = useState(true)
  const [errors, setErrors] = useState({})
  const [submitting, setSubmitting] = useState(false)

  const prefillDemo = () => {
    setForm({ email: DEMO_ACCOUNT.email, password: DEMO_ACCOUNT.password })
    setErrors({})
    // 不自动提交：让访客自己点登录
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

  return (
    <AuthShell
      eyebrow="Sign in / 登录"
      title="欢迎回来"
      subtitle="使用邮箱密码或第三方账号进入工作台。"
    >
      <form onSubmit={handleSubmit} noValidate className="mt-8 space-y-5">
        {errors.form ? (
          <div
            role="alert"
            className="border border-error-200 bg-error-50 px-3 py-2 text-sm text-error-700"
          >
            {errors.form}
          </div>
        ) : null}

        <div>
          <label
            htmlFor="login-email"
            className="mb-2 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
          >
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
            className="mb-2 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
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

        <div className="flex items-center justify-between">
          <Checkbox
            label="记住我"
            checked={remember}
            onCheckedChange={checked => setRemember(checked === true)}
            disabled={submitting}
          />
          <Link
            to="/forgot-password"
            className="text-xs text-gray-500 underline-offset-4 transition-colors hover:text-gray-900 hover:underline"
          >
            忘记密码？
          </Link>
        </div>

        <Button type="submit" fullWidth loading={submitting} disabled={submitting}>
          {submitting ? '登录中...' : '登录'}
        </Button>
      </form>

      <OAuthButtons actionLabel="登录" />

      <p className="mt-6 text-center text-sm text-gray-600">
        还没有账号？{' '}
        <Link to="/register" className="font-medium text-gray-900 underline underline-offset-4">
          立即注册
        </Link>
      </p>

      <div className="mt-8 border-t border-gray-300 pt-5">
        <div className="flex items-center justify-between gap-3">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500">
              体验账号
            </p>
            <p className="mt-1 font-mono text-[11px] text-gray-700">
              {DEMO_ACCOUNT.email} / {DEMO_ACCOUNT.password}
            </p>
          </div>
          <button
            type="button"
            className="link-quiet font-mono text-[10px] uppercase tracking-[0.14em]"
            onClick={prefillDemo}
          >
            填入
          </button>
        </div>
      </div>
    </AuthShell>
  )
}
