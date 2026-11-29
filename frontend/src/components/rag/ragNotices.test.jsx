import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { RagBetaNotice } from './RagBetaNotice'
import { JudgeNoiseNotice } from './JudgeNoiseNotice'

describe('RAG Beta / 噪声提示', () => {
  it('统一展示 beta、invalid/skipped、target 通过率与已知限制入口', async () => {
    const user = userEvent.setup()
    render(
      <RagBetaNotice
        issues={[
          { key: 'invalid', label: 'invalid', count: 2 },
          { key: 'skipped', label: 'skipped', count: 1 },
        ]}
      />
    )

    expect(screen.getByRole('note', { name: '评测 Beta 与已知限制' })).toBeInTheDocument()
    expect(screen.getByText('Judge 评测为 beta，结果需结合人工复核')).toBeInTheDocument()
    expect(screen.getByText(/invalid、skipped 与失败会原样展示/)).toBeInTheDocument()
    expect(screen.getByText(/invalid\s*2/)).toBeInTheDocument()
    expect(screen.getByText(/skipped\s*1/)).toBeInTheDocument()
    await user.click(screen.getByText('查看已知限制与演示口径'))
    expect(screen.getByText(/不承诺 target 通过率/)).toBeInTheDocument()
    expect(screen.getByText(/mock 适配器只验证产品链路/)).toBeInTheDocument()
  })

  it('噪声提示固定展示，同配置时升级为强警告', () => {
    const { rerender } = render(<JudgeNoiseNotice />)

    expect(screen.getByRole('note', { name: 'Judge β 噪声提示' })).toBeInTheDocument()
    expect(screen.getByText(/±0.2 波动/)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()

    rerender(<JudgeNoiseNotice sameConfig />)

    expect(screen.getByRole('alert')).toHaveTextContent('同配置比较')
    expect(screen.getByRole('alert')).toHaveTextContent('不能作为优化结论')
  })
})
