import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { PageLoading } from './PageLoading'

describe('PageLoading', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('默认渲染紧凑加载态', () => {
    render(<PageLoading label="加载数据中..." />)

    expect(screen.getByRole('status')).toHaveTextContent('加载数据中...')
    expect(screen.queryByRole('button', { name: '重新加载' })).toBeNull()
  })

  it('fullscreen 模式渲染品牌骨架屏', () => {
    render(<PageLoading fullscreen label="正在连接工作台..." />)

    const status = screen.getByRole('status')
    expect(status).toHaveTextContent('AI Insight Hub')
    expect(status).toHaveTextContent('智能对话洞察与 RAG 体检工作台')
    expect(status).toHaveTextContent('正在连接工作台...')
  })

  it('超时后展示重试提示并触发 onRetry', () => {
    vi.useFakeTimers()
    const onRetry = vi.fn()
    render(<PageLoading fullscreen label="加载中..." timeoutMs={5000} onRetry={onRetry} />)

    expect(screen.queryByRole('button', { name: '重新加载' })).toBeNull()

    act(() => {
      vi.advanceTimersByTime(5000)
    })

    expect(screen.getByText(/加载耗时较长/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '重新加载' }))
    expect(onRetry).toHaveBeenCalledTimes(1)
  })
})
