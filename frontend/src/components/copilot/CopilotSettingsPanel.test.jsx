import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { CopilotSettingsPanel } from './CopilotSettingsPanel'
import { useCopilotConfigQuery, useUpdateCopilotConfig } from '../../hooks/useCopilot'

vi.mock('../../hooks/useCopilot', () => ({
  useCopilotConfigQuery: vi.fn(),
  useUpdateCopilotConfig: vi.fn(),
}))

const SAMPLE_CONFIG = {
  cleaning: {
    enabled: true,
    mode: 'readonly',
    custom_instructions: '优先检查合规风险',
    quick_prompts: ['总结当前清洗结果'],
  },
  rag_evaluation: {
    enabled: true,
    mode: 'readonly',
    allow_playground_probe: true,
    custom_instructions: '直接给 Top 3 优化建议',
    quick_prompts: ['给出优化方案'],
  },
  sample_limit: 20,
  max_steps: 6,
}

describe('CopilotSettingsPanel', () => {
  const mutateAsync = vi.fn()

  beforeEach(() => {
    vi.clearAllMocks()
    useUpdateCopilotConfig.mockReturnValue({ mutateAsync, isPending: false })
  })

  it('加载中展示占位文案', () => {
    useCopilotConfigQuery.mockReturnValue({ data: null, isLoading: true })
    render(<CopilotSettingsPanel />)
    expect(screen.getByText('加载 AI 助手配置中…')).toBeInTheDocument()
  })

  it('支持切换双模块开关、权限档位、指令、快捷提问和预算并保存', async () => {
    useCopilotConfigQuery.mockReturnValue({
      data: structuredClone(SAMPLE_CONFIG),
      isLoading: false,
    })
    mutateAsync.mockResolvedValueOnce(SAMPLE_CONFIG)

    const user = userEvent.setup()
    render(<CopilotSettingsPanel />)

    // 切换数据清洗开关
    await user.click(screen.getByRole('switch', { name: '启用数据清洗助手' }))

    // 修改 RAG 评测助手权限档位
    await user.click(screen.getByRole('combobox', { name: 'RAG 评测调优助手权限档位' }))
    await user.click(screen.getByRole('option', { name: '允许确认动作卡片（人工确认后执行）' }))
    await user.click(
      screen.getByRole('switch', { name: '允许对话内 Playground 实测求证（单轮最多 3 组）' })
    )

    // 修改业务补充指令与快捷提问
    const instructionAreas = screen.getAllByPlaceholderText(/电商售后知识库/)
    await user.clear(instructionAreas[0])
    await user.type(instructionAreas[0], '聚焦退换货规则')

    const textareas = screen.getAllByRole('textbox')
    // textareas 顺序：[cleaning 指令, cleaning 快捷提问, rag 指令, rag 快捷提问, sample_limit(number不在textbox), ...]
    fireEvent.change(textareas[3], { target: { value: '第一条提问\n  \n第二条提问' } })

    // 修改抽样上限和最大步数
    const spinbuttons = screen.getAllByRole('spinbutton')
    fireEvent.change(spinbuttons[0], { target: { value: '35' } })
    fireEvent.change(spinbuttons[1], { target: { value: '8' } })

    await user.click(screen.getByRole('button', { name: '保存 AI 助手配置' }))

    expect(mutateAsync).toHaveBeenCalledWith({
      cleaning: {
        enabled: false,
        mode: 'readonly',
        custom_instructions: '聚焦退换货规则',
        quick_prompts: ['总结当前清洗结果'],
      },
      rag_evaluation: {
        enabled: true,
        mode: 'hitl_draft',
        allow_playground_probe: false,
        custom_instructions: '直接给 Top 3 优化建议',
        quick_prompts: ['第一条提问', '第二条提问'],
      },
      sample_limit: 35,
      max_steps: 8,
    })
  })
})
