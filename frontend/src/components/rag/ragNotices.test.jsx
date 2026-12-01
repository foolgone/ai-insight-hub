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
    expect(screen.getByText('自动评测结果为参考指标，建议结合人工复核')).toBeInTheDocument()
    expect(screen.getByText(/无效、跳过或失败的用例会如实保留并展示/)).toBeInTheDocument()
    expect(screen.getByText(/invalid\s*2/)).toBeInTheDocument()
    expect(screen.getByText(/skipped\s*1/)).toBeInTheDocument()
    await user.click(screen.getByText('查看评测说明与注意事项'))
    expect(screen.getByText(/自动评分仅供参考/)).toBeInTheDocument()
    expect(screen.getByText(/Mock 适配器仅用于联调与流程验证/)).toBeInTheDocument()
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
