import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import AuthCallback from './index'
import { exchangeOAuthCode } from '../../api/auth'
import { clearAuth } from '../../lib/authStorage'
import { clearAccessToken } from '../../lib/token'
import { useAuthStore } from '../../stores/authStore'

vi.mock('../../api/auth', () => ({
  exchangeOAuthCode: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
}))

const USER = { id: 'u-gh', email: 'gh@example.com', name: 'octocat', role: 'user' }

function renderCallback(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/auth/callback" element={<AuthCallback />} />
        <Route path="/dashboard" element={<div>dashboard-page</div>} />
        <Route path="/login" element={<div>login-page</div>} />
      </Routes>
    </MemoryRouter>
  )
}

describe('AuthCallback', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    clearAuth()
    clearAccessToken()
    useAuthStore.setState({ user: null, remember: false })
  })

  afterEach(() => {
    clearAuth()
    clearAccessToken()
    useAuthStore.setState({ user: null, remember: false })
  })

  it('携带 code 时换取会话并跳转工作台', async () => {
    exchangeOAuthCode.mockResolvedValue({ user: USER, access_token: 'oauth-token' })
    renderCallback('/auth/callback?code=one-time-code&provider=github')

    expect(await screen.findByText('dashboard-page')).toBeInTheDocument()
    expect(exchangeOAuthCode).toHaveBeenCalledTimes(1)
    expect(exchangeOAuthCode).toHaveBeenCalledWith('one-time-code')
    expect(useAuthStore.getState().user).toEqual(USER)
  })

  it('携带 error 参数时展示错误提示且不调用 exchange', async () => {
    renderCallback('/auth/callback?error=OAUTH_IDENTITY_CONFLICT')

    expect(await screen.findByRole('alert')).toHaveTextContent('该第三方账号已绑定其他用户')
    expect(exchangeOAuthCode).not.toHaveBeenCalled()
  })

  it('缺少 code 时直接提示错误', async () => {
    renderCallback('/auth/callback')

    expect(await screen.findByRole('alert')).toHaveTextContent('缺少登录授权凭证')
    expect(exchangeOAuthCode).not.toHaveBeenCalled()
  })
})
