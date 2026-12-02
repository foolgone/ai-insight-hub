import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ErrorBoundary } from './ErrorBoundary'

function Boom({ shouldThrow }) {
  if (shouldThrow) throw new Error('route boom')
  return <div>正常内容</div>
}

describe('ErrorBoundary route-level recovery (Phase 2-B)', () => {
  it('resets automatically when resetKey changes and supports inline retry button', async () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const user = userEvent.setup()

    const { rerender } = render(
      <ErrorBoundary resetKey="/route-a" compact>
        <Boom shouldThrow />
      </ErrorBoundary>
    )
    expect(screen.getByRole('alert')).toHaveTextContent('页面出错了')
    expect(screen.getByRole('button', { name: '重试当前页' })).toBeInTheDocument()

    // 切换路由（resetKey 变更）自动恢复
    rerender(
      <ErrorBoundary resetKey="/route-b" compact>
        <Boom shouldThrow={false} />
      </ErrorBoundary>
    )
    expect(screen.getByText('正常内容')).toBeInTheDocument()

    // 再次崩溃后点击「重试当前页」恢复
    rerender(
      <ErrorBoundary resetKey="/route-c" compact>
        <Boom shouldThrow />
      </ErrorBoundary>
    )
    expect(screen.getByRole('alert')).toBeInTheDocument()
    rerender(
      <ErrorBoundary resetKey="/route-c" compact>
        <Boom shouldThrow={false} />
      </ErrorBoundary>
    )
    await user.click(screen.getByRole('button', { name: '重试当前页' }))
    expect(screen.getByText('正常内容')).toBeInTheDocument()

    spy.mockRestore()
  })
})
