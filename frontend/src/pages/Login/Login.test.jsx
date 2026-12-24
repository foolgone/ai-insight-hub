import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import Login from './index'
import { fetchOAuthProviders, login as loginApi } from '../../api/auth'
import { clearOAuthProvidersCache } from '../../hooks/useOAuthProviders'
import { clearAuth } from '../../lib/authStorage'
import * as demoAccount from '../../lib/demoAccount'
import { clearAccessToken } from '../../lib/token'
import { useAuthStore } from '../../stores/authStore'

vi.mock('../../api/auth', () => ({
  login: vi.fn(),
  logout: vi.fn(),
  fetchCurrentUser: vi.fn(),
  fetchOAuthProviders: vi.fn(),
  getOAuthAuthorizeUrl: provider => `/api/v1/auth/oauth/${provider}/authorize`,
}))

const USER = { id: 'u1', email: 'user@example.com', name: '用户', role: 'user' }

function renderLogin(path = '/login') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/dashboard" element={<div>dashboard-page</div>} />
        <Route path="/data-sources" element={<div>datasources-page</div>} />
      </Routes>
    </MemoryRouter>
  )
}

async function fillCredentials(user) {
  await user.type(screen.getByLabelText('邮箱'), 'user@example.com')
  await user.type(screen.getByLabelText('密码'), 'secret-123')
}

describe('Login', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    clearOAuthProvidersCache()
    fetchOAuthProviders.mockResolvedValue({ providers: [] })
    clearAuth()
    clearAccessToken()
    useAuthStore.setState({ user: null, remember: false })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    clearOAuthProvidersCache()
    clearAuth()
    clearAccessToken()
    useAuthStore.setState({ user: null, remember: false })
  })

  it('空表单提交时展示校验错误且不请求登录', async () => {
    const user = userEvent.setup()
    renderLogin()

    await user.click(screen.getByRole('button', { name: '登录' }))

    expect(screen.getByText('请输入邮箱')).toBeInTheDocument()
    expect(screen.getByText('请输入密码')).toBeInTheDocument()
    expect(loginApi).not.toHaveBeenCalled()
  })

  it('登录成功后按 returnUrl 跳转并默认不记住我（仅 sessionStorage）', async () => {
    loginApi.mockResolvedValue({
      user: USER,
      access_token: 'access',
    })
    const user = userEvent.setup()
    renderLogin('/login?returnUrl=%2Fdata-sources')

    expect(screen.getByRole('checkbox', { name: '记住我' })).not.toBeChecked()
    expect(screen.getByText('7 天内免重登，公共设备请勿勾选')).toBeInTheDocument()

    await fillCredentials(user)
    await user.click(screen.getByRole('button', { name: '登录' }))

    expect(loginApi).toHaveBeenCalledWith({
      email: 'user@example.com',
      password: 'secret-123',
    })
    expect(await screen.findByText('datasources-page')).toBeInTheDocument()
    expect(useAuthStore.getState().user).toEqual(USER)
    expect(useAuthStore.getState().remember).toBe(false)
    expect(localStorage.getItem('aiih.auth')).toBeNull()
    expect(sessionStorage.getItem('aiih.auth')).toContain(USER.email)
    expect(sessionStorage.getItem('aiih.auth')).not.toContain('refresh')
    expect(sessionStorage.getItem('aiih.auth')).not.toContain('access')
  })

  it('勾选记住我后持久化用户信息到 localStorage', async () => {
    loginApi.mockResolvedValue({
      user: USER,
      access_token: 'access',
    })
    const user = userEvent.setup()
    renderLogin()

    await user.click(screen.getByRole('checkbox', { name: '记住我' }))
    await fillCredentials(user)
    await user.click(screen.getByRole('button', { name: '登录' }))

    expect(await screen.findByText('dashboard-page')).toBeInTheDocument()
    expect(useAuthStore.getState().remember).toBe(true)
    expect(localStorage.getItem('aiih.auth')).toContain(USER.email)
  })

  it('登录失败展示错误文案并保持未登录', async () => {
    loginApi.mockRejectedValue({
      status: 401,
      code: 'AUTH_INVALID_CREDENTIALS',
      message: 'Invalid credentials',
    })
    const user = userEvent.setup()
    renderLogin()

    await fillCredentials(user)
    await user.click(screen.getByRole('button', { name: '登录' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('邮箱或密码错误')
    expect(useAuthStore.getState().user).toBeNull()
  })

  it('支持密码显示/隐藏切换且提交中禁用输入', async () => {
    loginApi.mockReturnValue(new Promise(() => {}))
    const user = userEvent.setup()
    renderLogin()

    await fillCredentials(user)
    const pwdInput = screen.getByLabelText('密码')
    expect(pwdInput).toHaveAttribute('type', 'password')
    await user.click(screen.getByRole('button', { name: '显示密码' }))
    expect(pwdInput).toHaveAttribute('type', 'text')

    await user.click(screen.getByRole('button', { name: '登录' }))

    const button = screen.getByRole('button', { name: '登录中...' })
    expect(button).toBeDisabled()
    expect(button).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByLabelText('邮箱')).toBeDisabled()
  })

  it('未启用第三方登录时副标题不提及第三方账号，且默认隐藏演示账号', async () => {
    renderLogin()

    await waitFor(() => expect(fetchOAuthProviders).toHaveBeenCalledTimes(1))
    expect(await screen.findByText('使用邮箱和密码进入工作台。')).toBeInTheDocument()
    expect(screen.queryByTestId('oauth-placeholder')).toBeNull()
    expect(screen.queryByRole('link', { name: /使用 GitHub 登录/ })).toBeNull()
    expect(screen.queryByText(/演示环境/)).toBeNull()
    expect(screen.queryByText(/demo123/)).toBeNull()
  })

  it('首帧加载第三方登录期间展示最终副标题与等高占位，避免文案闪烁与位移', async () => {
    let resolveProviders
    fetchOAuthProviders.mockReturnValue(
      new Promise(resolve => {
        resolveProviders = resolve
      })
    )
    renderLogin()

    expect(screen.getByText('使用邮箱密码或第三方账号进入工作台。')).toBeInTheDocument()
    expect(screen.queryByText('使用邮箱和密码进入工作台。')).toBeNull()
    const placeholder = screen.getByTestId('oauth-placeholder')
    expect(placeholder).toHaveAttribute('aria-busy', 'true')

    resolveProviders({ providers: [{ provider: 'github', name: 'GitHub' }] })

    const githubLink = await screen.findByRole('link', { name: /使用 GitHub 登录/ })
    expect(githubLink).toHaveAttribute('href', '/api/v1/auth/oauth/github/authorize')
    expect(screen.queryByTestId('oauth-placeholder')).toBeNull()
    expect(screen.getByText('使用邮箱密码或第三方账号进入工作台。')).toBeInTheDocument()
  })

  it('命中 sessionStorage 缓存时刷新首帧直接渲染第三方按钮且无占位', async () => {
    sessionStorage.setItem(
      'aiih.oauth_providers',
      JSON.stringify([{ provider: 'github', name: 'GitHub' }])
    )
    fetchOAuthProviders.mockReturnValue(new Promise(() => {}))
    renderLogin()

    expect(screen.getByText('使用邮箱密码或第三方账号进入工作台。')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /使用 GitHub 登录/ })).toHaveAttribute(
      'href',
      '/api/v1/auth/oauth/github/authorize'
    )
    expect(screen.queryByTestId('oauth-placeholder')).toBeNull()
  })

  it('后端启用 GitHub OAuth 时副标题与第三方按钮同步渲染', async () => {
    fetchOAuthProviders.mockResolvedValue({
      providers: [{ provider: 'github', name: 'GitHub' }],
    })
    renderLogin()

    const githubLink = await screen.findByRole('link', { name: /使用 GitHub 登录/ })
    expect(githubLink).toHaveAttribute('href', '/api/v1/auth/oauth/github/authorize')
    expect(screen.getByText('使用邮箱密码或第三方账号进入工作台。')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '立即注册' })).toHaveAttribute('href', '/register')
    expect(screen.getByRole('link', { name: '忘记密码？' })).toHaveAttribute(
      'href',
      '/forgot-password'
    )
  })

  it('演示模式下展示警示说明与一键填入按钮，但不展示明文密码', async () => {
    vi.spyOn(demoAccount, 'isDemoMode').mockReturnValue(true)
    const user = userEvent.setup()
    renderLogin()

    expect(screen.getByText('演示环境 · 数据可能定期清空')).toBeInTheDocument()
    expect(screen.queryByText(/demo123/)).toBeNull()

    await user.click(screen.getByRole('button', { name: '一键填入演示账号' }))
    expect(screen.getByLabelText('邮箱')).toHaveValue(demoAccount.DEMO_ACCOUNT.email)
    expect(screen.getByLabelText('密码')).toHaveValue(demoAccount.DEMO_ACCOUNT.password)
  })
})
