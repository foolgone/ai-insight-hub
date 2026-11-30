import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { LlmCostCard } from './LlmCostCard'

const mockUseCostSummaryQuery = vi.fn()

vi.mock('../../hooks/useCostSummary', () => ({
  useCostSummaryQuery: (...args) => mockUseCostSummaryQuery(...args),
}))

describe('LlmCostCard', () => {
  it('renders empty state when no calls exist', () => {
    mockUseCostSummaryQuery.mockReturnValue({
      isLoading: false,
      isError: false,
      data: { days: 7, total_calls: 0, daily: [], by_model: [] },
      refetch: vi.fn(),
    })
    render(<LlmCostCard />)
    expect(screen.getByText('LLM 成本与 Token 看板')).toBeInTheDocument()
    expect(screen.getByText('暂无 LLM 调用记录')).toBeInTheDocument()
  })

  it('renders cost, token, top model breakdown and supports refresh + period switch', async () => {
    const user = userEvent.setup()
    const refetch = vi.fn()
    mockUseCostSummaryQuery.mockReturnValue({
      isLoading: false,
      isError: false,
      data: {
        days: 7,
        total_calls: 12,
        success_calls: 11,
        failed_calls: 1,
        input_tokens: 1_200_000,
        output_tokens: 300,
        total_tokens: 15000,
        total_cost: 0.4567,
        today_cost: 0.1234,
        key_source: { server_calls: 10, server_cost: 0.4, user_calls: 2, user_cost: 0.0567 },
        daily: [{ date: '2026-11-30', calls: 12, total_tokens: 15000, total_cost: 0.4567 }],
        by_model: [
          {
            service: 'dashscope',
            model: 'qwen-max',
            calls: 12,
            total_tokens: 15000,
            total_cost: 0.4567,
          },
        ],
      },
      refetch,
    })
    render(<LlmCostCard />)
    expect(screen.getByText('15.0k')).toBeInTheDocument()
    expect(screen.getByText('qwen-max')).toBeInTheDocument()
    expect(screen.getByText('12 · 91.7%')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '刷新成本数据' }))
    expect(refetch).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('combobox', { name: /选择统计周期/ }))
    await user.click(await screen.findByRole('option', { name: '最近 30 天' }))
    expect(mockUseCostSummaryQuery).toHaveBeenLastCalledWith(30)
  })
})
