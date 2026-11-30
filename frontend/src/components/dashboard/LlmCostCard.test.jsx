import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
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

  it('renders cost, token, and top model breakdown', () => {
    mockUseCostSummaryQuery.mockReturnValue({
      isLoading: false,
      isError: false,
      data: {
        days: 7,
        total_calls: 12,
        success_calls: 11,
        failed_calls: 1,
        input_tokens: 12000,
        output_tokens: 3000,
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
      refetch: vi.fn(),
    })
    render(<LlmCostCard />)
    expect(screen.getByText('15.0k')).toBeInTheDocument()
    expect(screen.getByText('qwen-max')).toBeInTheDocument()
    expect(screen.getByText('12 · 91.7%')).toBeInTheDocument()
  })
})
