import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { resetPassword, sendEmailCode } from '../../api/auth'
import { AuthShell } from '../../components/auth/AuthShell'
import { PasswordStrengthHint } from '../../components/auth/PasswordStrengthHint'
import { Button } from '../../components/Button'
import { Input } from '../../components/Input'
import { getErrorMessage } from '../../lib/errorMessages'
import { validatePassword } from '../../lib/passwordRules'
import { notify } from '../../lib/toast'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const CODE_PATTERN = /^\d{6}$/
const DEFAULT_COOLDOWN = 60

export default function ForgotPassword() {
  const navigate = useNavigate()

  const [step, setStep] = useState(1)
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

  const handleSendCode = async event => {
    if (event) event.preventDefault()
    if (sendingCode || cooldown > 0) return

    const email = form.email.trim()
    if (!email) {
      setErrors({ email: '请输入邮箱' })
      return
    }
    if (!EMAIL_PATTERN.test(email)) {
      setErrors({ email: '邮箱格式不正确' })
      return
    }

    setSendingCode(true)
    setErrors({})
    try {
      const res = await sendEmailCode({ email, purpose: 'reset_password' })
      setCooldown(res?.cooldown || DEFAULT_COOLDOWN)
      setStep(2)
      notify.success('如果该邮箱已注册，验证码已发送')
    } catch (error) {
      const message = getErrorMessage(error)
      setErrors({ form: message })
      notify.error(message)
    } finally {
      setSendingCode(false)
    }
  }

  const handleChangeEmail = () => {
    setStep(1)
    setForm(current => ({
      ...current,
      verification_code: '',
      new_password: '',
      confirmPassword: '',
    }))
    setErrors({})
  }

  const validateReset = () => {
    const nextErrors = {}
    const code = form.verification_code.trim()

    if (!code) nextErrors.verification_code = '请输入 6 位邮箱验证码'
    else if (!CODE_PATTERN.test(code)) nextErrors.verification_code = '验证码为 6 位数字'

    const passwordError = validatePassword(form.new_password, { fieldLabel: '新密码' })
    if (passwordError) nextErrors.new_password = passwordError

    if (!form.confirmPassword) nextErrors.confirmPassword = '请再次输入新密码'
    else if (form.confirmPassword !== form.new_password) {
      nextErrors.confirmPassword = '两次输入的密码不一致'
    }

    setErrors(nextErrors)
    return Object.keys(nextErrors).length === 0
  }

  const handleResetSubmit = async event => {
    event.preventDefault()
    if (submitting || !validateReset()) return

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
      subtitle={
        step === 1 ? '先输入注册邮箱并获取验证码。' : '输入邮件中的 6 位验证码并设置新密码。'
      }
    >
      {/* 两步进度指示 */}
      <ol
        aria-label="重置密码步骤"
        className="mt-6 grid grid-cols-2 gap-2 rounded-lg bg-gray-100 p-1 text-xs font-medium"
      >
        <li
          className={`flex items-center justify-center rounded-md py-1.5 transition-colors ${
            step === 1 ? 'bg-white text-primary-700 shadow-sm' : 'text-gray-600'
          }`}
          aria-current={step === 1 ? 'step' : undefined}
        >
          1. 验证邮箱
        </li>
        <li
          className={`flex items-center justify-center rounded-md py-1.5 transition-colors ${
            step === 2 ? 'bg-white text-primary-700 shadow-sm' : 'text-gray-600'
          }`}
          aria-current={step === 2 ? 'step' : undefined}
        >
          2. 重置密码
        </li>
      </ol>

      {step === 1 ? (
        <form onSubmit={handleSendCode} noValidate className="mt-6 space-y-5">
          {errors.form ? (
            <div
              role="alert"
              className="rounded-lg border border-error-200 bg-error-50 px-3.5 py-2.5 text-sm text-error-700"
            >
              {errors.form}
            </div>
          ) : null}

          <div>
            <label htmlFor="reset-email" className="mb-1.5 block text-xs font-medium text-gray-700">
              注册邮箱
            </label>
            <Input
              id="reset-email"
              type="email"
              value={form.email}
              onChange={value => updateField('email', value)}
              placeholder="you@example.com"
              error={errors.email}
              disabled={sendingCode}
              autoComplete="email"
            />
          </div>

          <Button
            type="submit"
            fullWidth
            size="lg"
            loading={sendingCode}
            disabled={sendingCode || cooldown > 0}
          >
            {cooldown > 0 ? `${cooldown}s 后重试` : '发送验证码'}
          </Button>
        </form>
      ) : (
        <form onSubmit={handleResetSubmit} noValidate className="mt-6 space-y-4">
          {errors.form ? (
            <div
              role="alert"
              className="rounded-lg border border-error-200 bg-error-50 px-3.5 py-2.5 text-sm text-error-700"
            >
              {errors.form}
            </div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-gray-200 bg-gray-50 px-3 py-2.5 text-xs">
            <span className="truncate text-gray-700">
              验证码已发送至{' '}
              <strong className="font-medium text-gray-900">{form.email.trim()}</strong>
            </span>
            <div className="flex shrink-0 items-center gap-3">
              <button
                type="button"
                onClick={handleChangeEmail}
                disabled={submitting}
                className="font-medium text-gray-600 underline-offset-2 hover:text-gray-900 hover:underline disabled:opacity-50"
              >
                更换邮箱
              </button>
              <button
                type="button"
                onClick={handleSendCode}
                disabled={sendingCode || cooldown > 0 || submitting}
                className="font-medium text-primary-700 underline-offset-2 hover:underline disabled:cursor-not-allowed disabled:text-gray-500 disabled:no-underline"
              >
                {cooldown > 0 ? `${cooldown}s 后重试` : '重新发送验证码'}
              </button>
            </div>
          </div>

          <div>
            <label htmlFor="reset-code" className="mb-1.5 block text-xs font-medium text-gray-700">
              邮箱验证码
            </label>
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

          <div>
            <label
              htmlFor="reset-new-password"
              className="mb-1.5 block text-xs font-medium text-gray-700"
            >
              新密码
            </label>
            <Input
              id="reset-new-password"
              type="password"
              value={form.new_password}
              onChange={value => updateField('new_password', value)}
              placeholder="请输入新密码"
              error={errors.new_password}
              disabled={submitting}
              autoComplete="new-password"
            />
            <PasswordStrengthHint password={form.new_password} />
          </div>

          <div>
            <label
              htmlFor="reset-confirm-password"
              className="mb-1.5 block text-xs font-medium text-gray-700"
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

          <Button type="submit" fullWidth size="lg" loading={submitting} disabled={submitting}>
            {submitting ? '重置中...' : '确认重置密码'}
          </Button>
        </form>
      )}

      <p className="mt-6 text-center text-sm text-gray-600">
        想起密码了？{' '}
        <Link to="/login" className="font-medium text-primary-700 underline underline-offset-4">
          返回登录
        </Link>
      </p>
    </AuthShell>
  )
}
