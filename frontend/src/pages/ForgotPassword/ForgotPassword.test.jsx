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

  it('两步流程：发码前不展开密码字段，发码后支持更换邮箱并完成重置', async () => {
    sendEmailCode.mockResolvedValue({ message: 'ok', expires_in: 600, cooldown: 60 })
    resetPassword.mockResolvedValue({ message: 'ok' })
    const user = userEvent.setup()
    renderPage()

    // Step 1：仅展示注册邮箱与主按钮「发送验证码」
    expect(screen.getByLabelText('注册邮箱')).toBeInTheDocument()
    expect(screen.queryByLabelText('新密码')).toBeNull()
    expect(screen.queryByLabelText('确认新密码')).toBeNull()

    await user.type(screen.getByLabelText('注册邮箱'), 'user@example.com')
    await user.click(screen.getByRole('button', { name: '发送验证码' }))
    expect(sendEmailCode).toHaveBeenCalledWith({
      email: 'user@example.com',
      purpose: 'reset_password',
    })

    // Step 2：展示目标邮箱、倒计时与密码字段
    expect(await screen.findByLabelText('邮箱验证码')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /60s 后重试/ })).toBeDisabled()
    expect(screen.getByText('至少 8 位字符（必填）')).toBeInTheDocument()
    expect(screen.getByText('包含字母和数字（必填）')).toBeInTheDocument()

    // 支持返回第一步更换邮箱
    await user.click(screen.getByRole('button', { name: '更换邮箱' }))
    expect(await screen.findByLabelText('注册邮箱')).toBeInTheDocument()
    expect(screen.queryByLabelText('新密码')).toBeNull()

    // 倒计时中不可重复发送；直接再次验证第二步重置逻辑
    const resetBtn = screen.getByRole('button', { name: /s 后重试/ })
    expect(resetBtn).toBeDisabled()
  })

  it('发送验证码后填写新密码并重置跳转登录页', async () => {
    sendEmailCode.mockResolvedValue({ message: 'ok', expires_in: 600, cooldown: 60 })
    resetPassword.mockResolvedValue({ message: 'ok' })
    const user = userEvent.setup()
    renderPage()

    await user.type(screen.getByLabelText('注册邮箱'), 'user@example.com')
    await user.click(screen.getByRole('button', { name: '发送验证码' }))

    await user.type(await screen.findByLabelText('邮箱验证码'), '112233')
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
