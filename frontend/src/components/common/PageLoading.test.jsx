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

  it('支持 list / metrics / form 三套骨架屏并在 8s 超时后显示重试按钮', () => {
    vi.useFakeTimers()
    const onRetry = vi.fn()
    const { rerender } = render(
      <PageLoading variant="list" label="加载列表..." onRetry={onRetry} />
    )

    expect(screen.getByTestId('page-skeleton-list')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('加载列表...')

    rerender(<PageLoading variant="metrics" label="加载指标..." onRetry={onRetry} />)
    expect(screen.getByTestId('page-skeleton-metrics')).toBeInTheDocument()

    rerender(<PageLoading variant="form" label="加载表单..." onRetry={onRetry} />)
    expect(screen.getByTestId('page-skeleton-form')).toBeInTheDocument()

    act(() => {
      vi.advanceTimersByTime(8000)
    })

    const retryBtn = screen.getByRole('button', { name: '加载较慢，点此重试' })
    fireEvent.click(retryBtn)
    expect(onRetry).toHaveBeenCalledTimes(1)
  })
})
