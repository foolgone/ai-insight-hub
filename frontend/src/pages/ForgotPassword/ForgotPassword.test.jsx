import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import ForgotPassword from './index'
import { resetPassword, sendEmailCode } from '../../api/auth'

vi.mock('../../api/auth', () => ({
  sendEmailCode: vi.fn(),
  resetPassword: vi.fn(),
}))

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/forgot-password']}>
      <Routes>
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/login" element={<div>login-page</div>} />
      </Routes>
    </MemoryRouter>
  )
}

describe('ForgotPassword', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('发送重置验证码并完成密码重置后跳回登录页', async () => {
    sendEmailCode.mockResolvedValue({ message: 'ok', expires_in: 600, cooldown: 60 })
    resetPassword.mockResolvedValue({ message: 'ok' })
    const user = userEvent.setup()
    renderPage()

    await user.type(screen.getByLabelText('注册邮箱'), 'user@example.com')
    await user.click(screen.getByRole('button', { name: '发送验证码' }))
    expect(sendEmailCode).toHaveBeenCalledWith({
      email: 'user@example.com',
      purpose: 'reset_password',
    })

    await user.type(screen.getByLabelText('邮箱验证码'), '112233')
    await user.type(screen.getByLabelText('新密码'), 'NewPassword123!')
    await user.type(screen.getByLabelText('确认新密码'), 'NewPassword123!')
    await user.click(screen.getByRole('button', { name: '确认重置密码' }))

    expect(resetPassword).toHaveBeenCalledWith({
      email: 'user@example.com',
      verification_code: '112233',
      new_password: 'NewPassword123!',
    })
    expect(await screen.findByText('login-page')).toBeInTheDocument()
  })
})
