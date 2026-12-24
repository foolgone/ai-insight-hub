import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import Register from './index'
import {
  fetchOAuthProviders,
  login as loginApi,
  register as registerApi,
  sendEmailCode,
} from '../../api/auth'
import { clearOAuthProvidersCache } from '../../hooks/useOAuthProviders'
import { clearAuth } from '../../lib/authStorage'
import { clearAccessToken } from '../../lib/token'
import { useAuthStore } from '../../stores/authStore'

vi.mock('../../api/auth', () => ({
  register: vi.fn(),
  sendEmailCode: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
  fetchCurrentUser: vi.fn(),
  fetchOAuthProviders: vi.fn(),
  getOAuthAuthorizeUrl: provider => `/api/v1/auth/oauth/${provider}/authorize`,
}))

const USER = { id: 'u-new', email: 'new@example.com', name: '新用户', role: 'user' }

function renderRegister() {
  return render(
    <MemoryRouter initialEntries={['/register']}>
      <Routes>
        <Route path="/register" element={<Register />} />
        <Route path="/login" element={<div>login-page</div>} />
        <Route path="/dashboard" element={<div>dashboard-page</div>} />
      </Routes>
    </MemoryRouter>
  )
}

describe('Register', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    clearOAuthProvidersCache()
    fetchOAuthProviders.mockResolvedValue({ providers: [] })
    clearAuth()
    clearAccessToken()
    useAuthStore.setState({ user: null, remember: false })
  })

  afterEach(() => {
    clearOAuthProvidersCache()
    clearAuth()
    clearAccessToken()
    useAuthStore.setState({ user: null, remember: false })
  })

  it('发送验证码进入倒计时并禁止重复点击', async () => {
    sendEmailCode.mockResolvedValue({ message: 'ok', expires_in: 600, cooldown: 60 })
    const user = userEvent.setup()
    renderRegister()

    await user.type(screen.getByLabelText('邮箱'), 'new@example.com')
    await user.click(screen.getByRole('button', { name: '发送验证码' }))

    expect(sendEmailCode).toHaveBeenCalledWith({ email: 'new@example.com', purpose: 'register' })
    const cooldownBtn = await screen.findByRole('button', { name: /60s 后重试/ })
    expect(cooldownBtn).toBeDisabled()
  })

  it('常驻展示密码规则、实时更新强度并校验长度、字母数字与一致性', async () => {
    const user = userEvent.setup()
    renderRegister()

    expect(screen.getByText('至少 8 位（必填）')).toBeInTheDocument()
    expect(screen.getByText('含字母和数字（必填）')).toBeInTheDocument()
    expect(screen.getByText('大小写或符号（建议）')).toBeInTheDocument()

    await user.type(screen.getByLabelText('邮箱'), 'new@example.com')
    await user.type(screen.getByLabelText('邮箱验证码'), '123456')
    await user.type(screen.getByLabelText('密码'), 'short')
    expect(screen.getByText('密码强度：弱')).toBeInTheDocument()

    await user.type(screen.getByLabelText('确认密码'), 'mismatch')
    await user.click(screen.getByRole('button', { name: '注册并进入工作台' }))

    expect(screen.getByText('密码至少 8 位')).toBeInTheDocument()
    expect(screen.getByText('两次输入的密码不一致')).toBeInTheDocument()
    expect(screen.getByText('请先阅读并勾选同意《服务条款》与《隐私政策》')).toBeInTheDocument()
    expect(registerApi).not.toHaveBeenCalled()

    await user.clear(screen.getByLabelText('密码'))
    await user.type(screen.getByLabelText('密码'), 'abcdefgh')
    expect(screen.getByText('密码强度：弱')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '注册并进入工作台' }))
    expect(screen.getByText('密码需同时包含字母和数字')).toBeInTheDocument()
    expect(registerApi).not.toHaveBeenCalled()

    await user.clear(screen.getByLabelText('密码'))
    await user.type(screen.getByLabelText('密码'), 'password1')
    expect(screen.getByText('密码强度：中')).toBeInTheDocument()

    await user.clear(screen.getByLabelText('密码'))
    await user.type(screen.getByLabelText('密码'), 'StrongPass123!')
    expect(screen.getByText('密码强度：强')).toBeInTheDocument()
  })

  it('点击服务条款与隐私政策打开说明弹窗且不改变勾选状态', async () => {
    const user = userEvent.setup()
    renderRegister()

    const termsCheckbox = screen.getByRole('checkbox', { name: /同意服务条款/ })
    expect(termsCheckbox).not.toBeChecked()

    await user.click(screen.getByRole('button', { name: '《服务条款》' }))
    expect(await screen.findByRole('dialog', { name: '服务条款' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '我知道了' }))
    expect(termsCheckbox).not.toBeChecked()

    await user.click(screen.getByRole('button', { name: '《隐私政策》' }))
    expect(await screen.findByRole('dialog', { name: '隐私政策' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '我知道了' }))
    expect(termsCheckbox).not.toBeChecked()
  })

  it('未勾选服务条款时阻止提交，勾选后注册成功自动登录并跳转工作台', async () => {
    registerApi.mockResolvedValue(USER)
    loginApi.mockResolvedValue({ user: USER, access_token: 'tok' })
    const user = userEvent.setup()
    renderRegister()

    await user.type(screen.getByLabelText('邮箱'), 'new@example.com')
    await user.type(screen.getByLabelText('邮箱验证码'), '654321')
    await user.type(screen.getByLabelText('昵称（选填）'), '新用户')
    await user.type(screen.getByLabelText('密码'), 'StrongPass123!')
    await user.type(screen.getByLabelText('确认密码'), 'StrongPass123!')
    await user.click(screen.getByRole('button', { name: '注册并进入工作台' }))

    expect(screen.getByText('请先阅读并勾选同意《服务条款》与《隐私政策》')).toBeInTheDocument()
    expect(registerApi).not.toHaveBeenCalled()

    await user.click(screen.getByRole('checkbox', { name: /同意服务条款/ }))
    await user.click(screen.getByRole('button', { name: '注册并进入工作台' }))

    expect(registerApi).toHaveBeenCalledWith({
      email: 'new@example.com',
      password: 'StrongPass123!',
      name: '新用户',
      verification_code: '654321',
    })
    expect(await screen.findByText('dashboard-page')).toBeInTheDocument()
    expect(useAuthStore.getState().user).toEqual(USER)
  })
})
