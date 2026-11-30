import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { RagMetricsTrendCard } from './RagMetricsTrendCard'

describe('RagMetricsTrendCard', () => {
  it('returns null when fewer than 2 runs have judge metrics', () => {
    const { container } = render(
      <RagMetricsTrendCard
        runs={[
          {
            id: '11111111-1111-1111-1111-111111111111',
            created_at: '2026-11-29T10:00:00Z',
            aggregate: { metrics: { faithfulness: { mean: 0.85 } } },
          },
        ]}
      />
    )
    expect(container.firstChild).toBeNull()
  })

  it('renders trend card when at least 2 runs have F/C/R metrics', () => {
    render(
      <RagMetricsTrendCard
        runs={[
          {
            id: '11111111-1111-1111-1111-111111111111',
            created_at: '2026-11-29T10:00:00Z',
            dataset_name: '售后集',
            aggregate: {
              metrics: {
                faithfulness: { mean: 0.82 },
                answer_correctness: { mean: 0.78 },
                answer_relevancy: { mean: 0.9 },
              },
            },
          },
          {
            id: '22222222-2222-2222-2222-222222222222',
            created_at: '2026-11-30T10:00:00Z',
            dataset_name: '售后集',
            aggregate: {
              metrics: {
                faithfulness: { mean: 0.88 },
                answer_correctness: { mean: 0.84 },
                answer_relevancy: { mean: 0.92 },
              },
            },
          },
        ]}
      />
    )
    expect(screen.getByText('F / C / R 历史指标趋势')).toBeInTheDocument()
    expect(screen.getByText('当前筛选下共 2 次有效评测')).toBeInTheDocument()
  })
})
