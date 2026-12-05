import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { resetPassword, sendEmailCode } from '../../api/auth'
import { AuthShell } from '../../components/auth/AuthShell'
import { Button } from '../../components/Button'
import { Input } from '../../components/Input'
import { getErrorMessage } from '../../lib/errorMessages'
import { notify } from '../../lib/toast'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const CODE_PATTERN = /^\d{6}$/
const DEFAULT_COOLDOWN = 60

export default function ForgotPassword() {
  const navigate = useNavigate()

  const [form, setForm] = useState({
    email: '',
    verification_code: '',
    new_password: '',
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
      const res = await sendEmailCode({ email, purpose: 'reset_password' })
      setCooldown(res?.cooldown || DEFAULT_COOLDOWN)
      notify.success('如果该邮箱已注册，验证码已发送')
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

    if (!form.new_password) nextErrors.new_password = '请输入新密码'
    else if (form.new_password.length < 8) nextErrors.new_password = '新密码至少 8 位'

    if (!form.confirmPassword) nextErrors.confirmPassword = '请再次输入新密码'
    else if (form.confirmPassword !== form.new_password) {
      nextErrors.confirmPassword = '两次输入的密码不一致'
    }

    setErrors(nextErrors)
    return Object.keys(nextErrors).length === 0
  }

  const handleSubmit = async event => {
    event.preventDefault()
    if (submitting || !validate()) return

    setSubmitting(true)
    try {
      await resetPassword({
        email: form.email.trim(),
        verification_code: form.verification_code.trim(),
        new_password: form.new_password,
      })
      notify.success('密码已重置，请使用新密码登录')
      navigate('/login', { replace: true })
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
      eyebrow="Reset password / 重置密码"
      title="找回密码"
      subtitle="通过注册邮箱验证码重置您的登录密码。"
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
            htmlFor="reset-email"
            className="mb-2 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
          >
            注册邮箱
          </label>
          <Input
            id="reset-email"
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
            htmlFor="reset-code"
            className="mb-2 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
          >
            邮箱验证码
          </label>
          <div className="flex items-start gap-2">
            <div className="min-w-0 flex-1">
              <Input
                id="reset-code"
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
            htmlFor="reset-new-password"
            className="mb-2 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
          >
            新密码
          </label>
          <Input
            id="reset-new-password"
            type="password"
            value={form.new_password}
            onChange={value => updateField('new_password', value)}
            placeholder="至少 8 位字符"
            error={errors.new_password}
            disabled={submitting}
            autoComplete="new-password"
          />
        </div>

        <div>
          <label
            htmlFor="reset-confirm-password"
            className="mb-2 block font-mono text-[10px] uppercase tracking-[0.16em] text-gray-500"
          >
            确认新密码
          </label>
          <Input
            id="reset-confirm-password"
            type="password"
            value={form.confirmPassword}
            onChange={value => updateField('confirmPassword', value)}
            placeholder="再次输入新密码"
            error={errors.confirmPassword}
            disabled={submitting}
            autoComplete="new-password"
          />
        </div>

        <Button type="submit" fullWidth loading={submitting} disabled={submitting}>
          {submitting ? '重置中...' : '确认重置密码'}
        </Button>
      </form>

      <p className="mt-6 text-center text-sm text-gray-600">
        想起密码了？{' '}
        <Link to="/login" className="font-medium text-gray-900 underline underline-offset-4">
          返回登录
        </Link>
      </p>
    </AuthShell>
  )
}
