import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { register as registerApi, sendEmailCode } from '../../api/auth'
import { AuthShell } from '../../components/auth/AuthShell'
import { OAuthButtons } from '../../components/auth/OAuthButtons'
import { useOAuthProviders } from '../../hooks/useOAuthProviders'
import { PasswordStrengthHint } from '../../components/auth/PasswordStrengthHint'
import { Button } from '../../components/Button'
import { Checkbox } from '../../components/Checkbox'
import { Input } from '../../components/Input'
import { Modal } from '../../components/Modal'
import { useAuth } from '../../hooks/useAuth'
import { getErrorMessage } from '../../lib/errorMessages'
import { validatePassword } from '../../lib/passwordRules'
import { notify } from '../../lib/toast'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const CODE_PATTERN = /^\d{6}$/
const DEFAULT_COOLDOWN = 60

const LEGAL_DOCS = {
  terms: {
    title: '服务条款',
    paragraphs: [
      '请在注册前仔细阅读本条款，勾选同意并完成注册后，即表示您同意遵守相关法律法规，并妥善保管账号凭据。',
      '请勿通过本平台上传侵犯他人隐私、知识产权或违反合规要求的数据；您对所接入的外部模型与 RAG 服务调用承担相应责任。',
      '平台保留根据安全与运维需要调整功能或暂停异常账号的权利。如有疑问，请联系平台管理员。',
    ],
  },
  privacy: {
    title: '隐私政策',
    paragraphs: [
      '我们仅收集提供账号认证、工作台数据隔离与操作审计所必需的信息（如邮箱、昵称与登录日志）。',
      '您的模型 API Key 与语音转写凭据在服务端采用加密存储，仅在您主动发起任务时解密调用。',
      '您可以随时在设置页管理绑定的第三方账号或联系管理员申请注销与删除个人数据。',
    ],
  },
}

export default function Register() {
  const navigate = useNavigate()
  const { login } = useAuth()
  const { providers, loading: loadingProviders } = useOAuthProviders()

  const [form, setForm] = useState({
    email: '',
    verification_code: '',
    name: '',
    password: '',
    confirmPassword: '',
  })
  const [agreedToTerms, setAgreedToTerms] = useState(false)
  const [errors, setErrors] = useState({})
  const [sendingCode, setSendingCode] = useState(false)
  const [cooldown, setCooldown] = useState(0)
  const [submitting, setSubmitting] = useState(false)
  const [legalDoc, setLegalDoc] = useState(null)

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

    const passwordError = validatePassword(form.password, { fieldLabel: '密码' })
    if (passwordError) nextErrors.password = passwordError

    if (!form.confirmPassword) nextErrors.confirmPassword = '请再次输入密码'
    else if (form.confirmPassword !== form.password)
      nextErrors.confirmPassword = '两次输入的密码不一致'

    if (!agreedToTerms) nextErrors.terms = '请先阅读并勾选同意《服务条款》与《隐私政策》'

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
        await login({ email, password: form.password, remember: false })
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

  const activeLegal = legalDoc ? LEGAL_DOCS[legalDoc] : null

  return (
    <AuthShell
      compact
      eyebrow="Sign up / 注册"
      title="创建账号"
      subtitle="通过邮箱验证码快速开通个人工作台。"
    >
      <form onSubmit={handleSubmit} noValidate className="mt-4 space-y-2.5">
        {errors.form ? (
          <div
            role="alert"
            className="rounded-lg border border-error-200 bg-error-50 px-3.5 py-2 text-sm text-error-700"
          >
            {errors.form}
          </div>
        ) : null}

        <div>
          <label htmlFor="register-email" className="mb-1 block text-xs font-medium text-gray-700">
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
          <label htmlFor="register-code" className="mb-1 block text-xs font-medium text-gray-700">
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
              variant="outline"
              disabled={sendingCode || cooldown > 0 || submitting}
              loading={sendingCode}
              onClick={handleSendCode}
              className="h-10 shrink-0 whitespace-nowrap"
            >
              {cooldown > 0 ? `${cooldown}s 后重试` : '发送验证码'}
            </Button>
          </div>
        </div>

        <div>
          <label htmlFor="register-name" className="mb-1 block text-xs font-medium text-gray-700">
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
            className="mb-1 block text-xs font-medium text-gray-700"
          >
            密码
          </label>
          <Input
            id="register-password"
            type="password"
            value={form.password}
            onChange={value => updateField('password', value)}
            placeholder="请输入密码"
            error={errors.password}
            disabled={submitting}
            autoComplete="new-password"
          />
          <PasswordStrengthHint password={form.password} compact />
        </div>

        <div>
          <label
            htmlFor="register-confirm-password"
            className="mb-1 block text-xs font-medium text-gray-700"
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

        <div className="pt-0.5">
          <div className="flex items-start gap-2">
            <Checkbox
              id="register-terms"
              checked={agreedToTerms}
              onCheckedChange={checked => {
                setAgreedToTerms(checked === true)
                setErrors(current => ({ ...current, terms: undefined, form: undefined }))
              }}
              disabled={submitting}
              ariaLabel="我已阅读并同意服务条款与隐私政策"
              className="mt-0.5"
            />
            <p className="text-xs leading-relaxed text-gray-600">
              <label htmlFor="register-terms" className="cursor-pointer">
                我已阅读并同意
              </label>
              <button
                type="button"
                onClick={() => setLegalDoc('terms')}
                className="mx-0.5 font-medium text-primary-700 underline underline-offset-2 hover:text-primary-800"
              >
                《服务条款》
              </button>
              与
              <button
                type="button"
                onClick={() => setLegalDoc('privacy')}
                className="mx-0.5 font-medium text-primary-700 underline underline-offset-2 hover:text-primary-800"
              >
                《隐私政策》
              </button>
            </p>
          </div>
          {errors.terms ? (
            <p role="alert" className="mt-1 text-xs text-error-600">
              {errors.terms}
            </p>
          ) : null}
        </div>

        <Button type="submit" fullWidth size="md" loading={submitting} disabled={submitting}>
          {submitting ? '注册中...' : '注册并进入工作台'}
        </Button>
      </form>

      <OAuthButtons actionLabel="继续" providers={providers} loading={loadingProviders} compact />

      <p className="mt-4 text-center text-sm text-gray-600">
        已有账号？{' '}
        <Link to="/login" className="font-medium text-primary-700 underline underline-offset-4">
          立即登录
        </Link>
      </p>

      <Modal
        open={Boolean(activeLegal)}
        onClose={() => setLegalDoc(null)}
        title={activeLegal?.title || ''}
        size="md"
        footer={
          <Button variant="primary" onClick={() => setLegalDoc(null)}>
            我知道了
          </Button>
        }
      >
        <div className="space-y-3 text-sm leading-relaxed text-gray-700">
          {activeLegal?.paragraphs.map((text, index) => (
            <p key={index}>{text}</p>
          ))}
        </div>
      </Modal>
    </AuthShell>
  )
}
