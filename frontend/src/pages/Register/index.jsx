import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { register as registerApi, sendEmailCode } from '../../api/auth'
import { AuthShell } from '../../components/auth/AuthShell'
import { OAuthButtons } from '../../components/auth/OAuthButtons'
import { Button } from '../../components/Button'
import { Input } from '../../components/Input'
import { useAuth } from '../../hooks/useAuth'
import { getErrorMessage } from '../../lib/errorMessages'
import { notify } from '../../lib/toast'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const CODE_PATTERN = /^\d{6}$/
const DEFAULT_COOLDOWN = 60

export default function Register() {
  const navigate = useNavigate()
  const { login } = useAuth()

  const [form, setForm] = useState({
    email: '',
    verification_code: '',
    name: '',
    password: '',
    confirmPassword: '',
  })
  const [errors, setErrors] = useState({})
  const [sendingCode, setSendingCode] = useState(false)
  const [cooldown, setCooldown] = useState(0)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (cooldown <= 0) return undefined
    const timer = window.setInterval(() => {
      setCooldown(prev => (prev <= 1 ? 0 : prev - 1))
    }, 1000)
    return () => window.clearInterval(timer)
  }, [cooldown])

  const updateField = (field, value) => {
    setForm(current => ({ ...current, [field]: value }))
    setErrors(current => ({ ...current, [field]: undefined, form: undefined }))
  }

  const handleSendCode = async () => {
    const email = form.email.trim()
    if (!email) {
      setErrors(current => ({ ...current, email: '请输入邮箱' }))
      return
    }
    if (!EMAIL_PATTERN.test(email)) {
      setErrors(current => ({ ...current, email: '邮箱格式不正确' }))
      return
    }

    setSendingCode(true)
    try {
      const res = await sendEmailCode({ email, purpose: 'register' })
      setCooldown(res?.cooldown || DEFAULT_COOLDOWN)
      notify.success('验证码已发送，请查收邮件')
    } catch (error) {
      const message = getErrorMessage(error)
      setErrors(current => ({ ...current, form: message }))
      notify.error(message)
    } finally {
      setSendingCode(false)
    }
  }

  const validate = () => {
    const nextErrors = {}
    const email = form.email.trim()
    const code = form.verification_code.trim()

    if (!email) nextErrors.email = '请输入邮箱'
    else if (!EMAIL_PATTERN.test(email)) nextErrors.email = '邮箱格式不正确'

    if (!code) nextErrors.verification_code = '请输入 6 位邮箱验证码'
    else if (!CODE_PATTERN.test(code)) nextErrors.verification_code = '验证码为 6 位数字'

    if (!form.password) nextErrors.password = '请输入密码'
    else if (form.password.length < 8) nextErrors.password = '密码至少 8 位'

    if (!form.confirmPassword) nextErrors.confirmPassword = '请再次输入密码'
    else if (form.confirmPassword !== form.password)
      nextErrors.confirmPassword = '两次输入的密码不一致'

    setErrors(nextErrors)
    return Object.keys(nextErrors).length === 0
  }

  const handleSubmit = async event => {
    event.preventDefault()
    if (submitting || !validate()) return

    setSubmitting(true)
    const email = form.email.trim()
    try {
      await registerApi({
        email,
        password: form.password,
        name: form.name.trim() || undefined,
        verification_code: form.verification_code.trim(),
      })

      try {
        await login({ email, password: form.password, remember: true })
        notify.success('注册成功，已自动登录')
        navigate('/dashboard', { replace: true })
      } catch {
        notify.success('注册成功，请登录')
        navigate('/login', { replace: true })
      }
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
      eyebrow="Sign up / 注册"
      title="创建账号"
      subtitle="通过邮箱验证码快速开通个人工作台。"
    >
      <form onSubmit={handleSubmit} noValidate className="mt-8 space-y-4">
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
            htmlFor="register-email"
            className="mb-2 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
          >
            邮箱
          </label>
          <Input
            id="register-email"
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
            htmlFor="register-code"
            className="mb-2 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
          >
            邮箱验证码
          </label>
          <div className="flex items-start gap-2">
            <div className="min-w-0 flex-1">
              <Input
                id="register-code"
                type="text"
                inputMode="numeric"
                maxLength={6}
                value={form.verification_code}
                onChange={value => updateField('verification_code', value)}
                placeholder="6 位数字验证码"
                error={errors.verification_code}
                disabled={submitting}
                autoComplete="one-time-code"
              />
            </div>
            <Button
              type="button"
              variant="secondary"
              disabled={sendingCode || cooldown > 0 || submitting}
              loading={sendingCode}
              onClick={handleSendCode}
              className="shrink-0 whitespace-nowrap"
            >
              {cooldown > 0 ? `${cooldown}s 后重试` : '发送验证码'}
            </Button>
          </div>
        </div>

        <div>
          <label
            htmlFor="register-name"
            className="mb-2 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
          >
            昵称（选填）
          </label>
          <Input
            id="register-name"
            type="text"
            value={form.name}
            onChange={value => updateField('name', value)}
            placeholder="默认使用邮箱前缀"
            disabled={submitting}
            autoComplete="name"
          />
        </div>

        <div>
          <label
            htmlFor="register-password"
            className="mb-2 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
          >
            密码
          </label>
          <Input
            id="register-password"
            type="password"
            value={form.password}
            onChange={value => updateField('password', value)}
            placeholder="至少 8 位字符"
            error={errors.password}
            disabled={submitting}
            autoComplete="new-password"
          />
        </div>

        <div>
          <label
            htmlFor="register-confirm-password"
            className="mb-2 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
          >
            确认密码
          </label>
          <Input
            id="register-confirm-password"
            type="password"
            value={form.confirmPassword}
            onChange={value => updateField('confirmPassword', value)}
            placeholder="再次输入密码"
            error={errors.confirmPassword}
            disabled={submitting}
            autoComplete="new-password"
          />
        </div>

        <Button type="submit" fullWidth loading={submitting} disabled={submitting}>
          {submitting ? '注册中...' : '注册并进入工作台'}
        </Button>
      </form>

      <OAuthButtons actionLabel="继续" />

      <p className="mt-6 text-center text-sm text-gray-600">
        已有账号？{' '}
        <Link to="/login" className="font-medium text-gray-900 underline underline-offset-4">
          立即登录
        </Link>
      </p>
    </AuthShell>
  )
}
