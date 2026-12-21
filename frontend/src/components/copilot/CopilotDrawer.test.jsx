import { beforeEach, describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { CopilotDrawer } from './CopilotDrawer'
import { streamCopilotMessage } from '../../api/copilot'
import { notify } from '../../lib/toast'

const clearMutateAsync = vi.fn()

const DEFAULT_SESSION = {
  session_id: null,
  scope_type: 'rag_run',
  scope_id: 'run-1',
  module_key: 'rag_evaluation',
  enabled: true,
  mode: 'readonly',
  sample_limit: 20,
  max_steps: 6,
  context_summary: { epistemic_boundary: 'blackbox_only' },
  quick_prompts: ['直接给出本次评测的 Top 3 系统优化方案'],
  messages: [],
}

let sessionMock = structuredClone(DEFAULT_SESSION)

vi.mock('../../hooks/useCopilot', () => ({
  copilotKeys: {
    all: ['copilot'],
    session: (t, id, c) => ['copilot', 'session', t, id, c || ''],
  },
  useCopilotSessionQuery: () => ({ data: sessionMock, isLoading: false }),
  useClearCopilotSession: () => ({ mutateAsync: clearMutateAsync, isPending: false }),
  useConfirmCopilotAction: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useCancelCopilotAction: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))

vi.mock('../../api/copilot', () => ({
  streamCopilotMessage: vi.fn(),
}))

vi.mock('../../lib/toast', () => ({
  notify: {
    success: vi.fn(),
    error: vi.fn(),
  },
}))

function renderDrawer(props = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <CopilotDrawer
          open
          onClose={() => {}}
          scopeType="rag_run"
          scopeId="run-1"
          title="RAG 评测调优助手"
          {...props}
        />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('CopilotDrawer', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    sessionMock = structuredClone(DEFAULT_SESSION)
    clearMutateAsync.mockResolvedValue(undefined)
  })

  it('空会话时展示黑盒边界标识与快捷提问，点击即可流式推送工具步骤和证据跳转，并支持展开工具细节与清空记录', async () => {
    const onCitationClick = vi.fn()
    const citation = {
      kind: 'rag_case',
      id: 'item-1',
      label: 'Q-001 · C=0.20',
      meta: { run_id: 'run-1' },
    }

    streamCopilotMessage.mockImplementationOnce(async (_st, _sid, _payload, { onEvent }) => {
      onEvent({ event: 'tool_start', data: { name: 'get_run_summary', label: '获取评测汇总' } })
      onEvent({
        event: 'tool_result',
        data: {
          name: 'get_run_summary',
          label: '获取评测汇总',
          status: 'ok',
          summary: '共 10 题',
          duration_ms: 15,
        },
      })
      onEvent({ event: 'token', data: { text: '建议先补充退换货口径。' } })
      onEvent({ event: 'citations', data: { citations: [citation] } })
      onEvent({
        event: 'done',
        data: { content: '建议先补充退换货口径。', citations: [citation] },
      })
    })

    const user = userEvent.setup()
    renderDrawer({ onCitationClick })

    expect(screen.getByText(/黑盒模式/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '直接给出本次评测的 Top 3 系统优化方案' }))

    await waitFor(() => {
      expect(streamCopilotMessage).toHaveBeenCalledWith(
        'rag_run',
        'run-1',
        expect.objectContaining({ content: '直接给出本次评测的 Top 3 系统优化方案' }),
        expect.any(Object)
      )
    })

    // 切到带持久化消息的视图验证历史记录渲染、工具折叠展开、证据跳转与清空记录
    sessionMock = {
      ...sessionMock,
      session_id: 'sess-1',
      messages: [
        {
          id: 'm1',
          role: 'user',
          content: '直接给出本次评测的 Top 3 系统优化方案',
          tool_calls: [],
          citations: [],
        },
        {
          id: 'm2',
          role: 'assistant',
          content: '建议先补充退换货口径。',
          tool_calls: [
            {
              name: 'get_run_summary',
              label: '获取评测汇总',
              status: 'ok',
              summary: '共 10 题',
              duration_ms: 15,
            },
          ],
          citations: [citation],
        },
      ],
    }

    renderDrawer({ onCitationClick })
    expect(screen.getByText('建议先补充退换货口径。')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /已执行 1 步数据查询/ }))
    expect(screen.getByText('获取评测汇总')).toBeInTheDocument()
    expect(screen.getByText('15ms')).toBeInTheDocument()

    // 证据列表默认折叠，展开后可点击跳转，再次点击收起
    expect(screen.queryByRole('button', { name: 'Q-001 · C=0.20' })).toBeNull()
    const citToggle = screen.getByRole('button', { name: /相关样本证据（共 1 条）/ })
    await user.click(citToggle)
    await user.click(screen.getByRole('button', { name: 'Q-001 · C=0.20' }))
    expect(onCitationClick).toHaveBeenCalledWith(citation)
    await user.click(citToggle)
    expect(screen.queryByRole('button', { name: 'Q-001 · C=0.20' })).toBeNull()

    // 验证顶部快捷 chip（messages.length > 0 分支）与 Popconfirm 清空
    await user.click(screen.getByRole('button', { name: '清空' }))
    await user.click(screen.getByRole('button', { name: '确认清空' }))
    expect(clearMutateAsync).toHaveBeenCalledTimes(1)
  })

  it('支持微调预算参数、Enter 发送、停止中断流与清洗作用域提示', async () => {
    let abortSignal = null
    let rejectStream = null
    streamCopilotMessage.mockImplementationOnce((_st, _sid, _payload, { onEvent, signal }) => {
      abortSignal = signal
      onEvent({
        event: 'tool_start',
        data: { name: 'get_cleaning_summary', label: '读取清洗概览' },
      })
      return new Promise((_resolve, reject) => {
        rejectStream = reject
        signal.addEventListener('abort', () => {
          const abortErr = new Error('aborted')
          abortErr.name = 'AbortError'
          reject(abortErr)
        })
      })
    })

    sessionMock = {
      ...sessionMock,
      scope_type: 'cleaning_datasource',
      scope_id: 'ds-1',
      module_key: 'cleaning',
      context_summary: { datasource_name: '售后工单数据源' },
      quick_prompts: ['排查低分集中问题'],
    }

    const user = userEvent.setup()
    renderDrawer({ scopeType: 'cleaning_datasource', scopeId: 'ds-1', compareRunId: 'run-0' })

    expect(screen.getByText('数据源 · 售后工单数据源')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '微调' }))
    fireEvent.change(screen.getByLabelText('单次抽样上限（5–50）'), { target: { value: '30' } })
    fireEvent.change(screen.getByLabelText('最大工具步数（1–10）'), { target: { value: '9' } })

    const textarea = screen.getByPlaceholderText(/追问清洗质量分布/)
    await user.type(textarea, '查看异常分布{Enter}')

    await waitFor(() => {
      expect(streamCopilotMessage).toHaveBeenCalledWith(
        'cleaning_datasource',
        'ds-1',
        {
          content: '查看异常分布',
          compare_run_id: 'run-0',
          sample_limit: 30,
          max_steps: 9,
        },
        expect.any(Object)
      )
    })

    expect(screen.getByText(/正在调用：读取清洗概览/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '停止' }))
    expect(abortSignal.aborted).toBe(true)
    expect(rejectStream).toBeTypeOf('function')
  })

  it('处理 SSE error 事件、请求异常告警以及模块停用状态', async () => {
    streamCopilotMessage.mockImplementationOnce(async (_st, _sid, _payload, { onEvent }) => {
      onEvent({ event: 'error', data: { message: '流内工具调用失败' } })
    })

    const user = userEvent.setup()
    renderDrawer()

    const textarea = screen.getByPlaceholderText(/追问系统优化方案/)
    await user.type(textarea, '测试错误事件')
    await user.click(screen.getByRole('button', { name: '发送' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('流内工具调用失败')

    streamCopilotMessage.mockRejectedValueOnce({ status: 500, message: '服务端异常' })
    await user.type(textarea, '测试异常抛出')
    await user.click(screen.getByRole('button', { name: '发送' }))

    await waitFor(() => expect(notify.error).toHaveBeenCalledWith('服务器异常，请稍后重试'))
    expect(screen.getByRole('alert')).toHaveTextContent('服务器异常，请稍后重试')

    sessionMock = { ...sessionMock, enabled: false }
    renderDrawer()
    expect(screen.getByText(/当前模块的 AI 助手已停用/)).toBeInTheDocument()
  })

  it('支持在微调面板切换为动作确认模式并流式渲染持久化 action_card', async () => {
    const actionCard = {
      action_id: 'act-stream-1',
      action_type: 'record_knowledge_gap',
      title: '登记知识缺口 · Q-001',
      summary: '知识盲区需补录',
      status: 'pending',
      risk_level: 'low',
      payload: { item_id: 'item-1', priority: 'high' },
      preview: { item_key: 'Q-001', query: '退款多久到账？' },
    }
    streamCopilotMessage.mockImplementationOnce(async (_st, _sid, _payload, { onEvent }) => {
      onEvent({ event: 'action_card', data: actionCard })
      onEvent({
        event: 'done',
        data: { content: '请核对卡片后确认。', action_cards: [actionCard] },
      })
    })

    const user = userEvent.setup()
    renderDrawer()

    await user.click(screen.getByRole('button', { name: '微调' }))
    await user.click(screen.getByRole('combobox', { name: '本次会话权限档位' }))
    await user.click(screen.getByRole('option', { name: '动作确认（HITL）' }))

    const textarea = screen.getByPlaceholderText(/追问系统优化方案/)
    await user.type(textarea, '生成知识缺口卡片{Enter}')

    await waitFor(() => {
      expect(streamCopilotMessage).toHaveBeenCalledWith(
        'rag_run',
        'run-1',
        expect.objectContaining({ mode: 'hitl_draft', content: '生成知识缺口卡片' }),
        expect.any(Object)
      )
    })

    sessionMock = {
      ...sessionMock,
      mode: 'hitl_draft',
      messages: [
        {
          id: 'm-card',
          role: 'assistant',
          content: '请核对卡片后确认。',
          tool_calls: [],
          citations: [],
          action_cards: [actionCard],
        },
      ],
    }
    renderDrawer()
    expect(screen.getByText('登记知识缺口 · Q-001')).toBeInTheDocument()
  })

  it('支持关闭对话内 Playground 实测并渲染流式与持久化 probe_report 对比卡片', async () => {
    const probeReport = {
      item_key: 'Q-002',
      query: '运费谁承担？',
      epistemic_boundary: 'graybox_full',
      winner_label: '方案A',
      probes_used: 1,
      probes_budget: 3,
      baseline: { scores: { answer_correctness: 0.3 } },
      variants: [
        {
          label: '方案A',
          params: { top_k: 10 },
          status: 'ok',
          scores: { answer_correctness: 0.9 },
          deltas: { answer_correctness: 0.6 },
          latency_ms: 210,
        },
      ],
    }

    streamCopilotMessage.mockImplementationOnce(async (_st, _sid, _payload, { onEvent }) => {
      onEvent({
        event: 'tool_result',
        data: {
          name: 'run_playground_probe',
          label: 'Playground 实测调参对比',
          status: 'ok',
          summary: '完成实测',
          duration_ms: 210,
          probe_report: probeReport,
        },
      })
      onEvent({
        event: 'done',
        data: {
          content: '实测验证方案A有效。',
          tool_calls: [{ name: 'run_playground_probe', probe_report: probeReport }],
        },
      })
    })

    const user = userEvent.setup()
    renderDrawer()

    await user.click(screen.getByRole('button', { name: '微调' }))
    await user.click(
      screen.getByRole('switch', { name: '允许对话内 Playground 实测求证（单轮最多 3 组）' })
    )

    const textarea = screen.getByPlaceholderText(/追问系统优化方案/)
    await user.type(textarea, '先试跑看看{Enter}')

    await waitFor(() => {
      expect(streamCopilotMessage).toHaveBeenCalledWith(
        'rag_run',
        'run-1',
        expect.objectContaining({ allow_playground_probe: false, content: '先试跑看看' }),
        expect.any(Object)
      )
    })

    sessionMock = {
      ...sessionMock,
      messages: [
        {
          id: 'm-probe',
          role: 'assistant',
          content: '实测验证方案A有效。',
          tool_calls: [
            {
              name: 'run_playground_probe',
              label: 'Playground 实测调参对比',
              status: 'ok',
              summary: '完成实测',
              duration_ms: 210,
              probe_report: probeReport,
            },
          ],
          citations: [],
          action_cards: [],
        },
      ],
    }
    renderDrawer()
    expect(screen.getByText('Playground 实测对比 · Q-002')).toBeInTheDocument()
  })

  it('渲染流式与持久化的清洗数据 export_artifact 导出卡片', async () => {
    const exportArtifact = {
      datasource_id: 'ds-1',
      datasource_name: '售后清洗库',
      format: 'md',
      format_label: 'Markdown (.md)',
      available_formats: [
        { value: 'md', label: 'Markdown (.md)' },
        { value: 'csv', label: 'CSV (.csv)' },
      ],
      matched_count: 8,
      export_count: 8,
      truncated: false,
      filters: {},
      include_original: false,
      limit: 2000,
      preview_md: '# 预览内容',
    }

    streamCopilotMessage.mockImplementationOnce(async (_st, _sid, _payload, { onEvent }) => {
      onEvent({
        event: 'tool_result',
        data: {
          name: 'export_cleaned_data',
          label: '生成清洗数据导出卡片',
          status: 'ok',
          summary: '命中 8 条',
          duration_ms: 42,
          export_artifact: exportArtifact,
        },
      })
      onEvent({
        event: 'done',
        data: {
          content: '已为您生成导出卡片。',
          tool_calls: [{ name: 'export_cleaned_data', export_artifact: exportArtifact }],
        },
      })
    })

    sessionMock = {
      ...sessionMock,
      messages: [
        {
          id: 'm-export',
          role: 'assistant',
          content: '已为您生成导出卡片。',
          tool_calls: [
            {
              name: 'export_cleaned_data',
              label: '生成清洗数据导出卡片',
              status: 'ok',
              summary: '命中 8 条',
              duration_ms: 42,
              export_artifact: exportArtifact,
            },
          ],
          citations: [],
          action_cards: [],
        },
      ],
    }

    renderDrawer({ scopeType: 'cleaning_datasource', scopeId: 'ds-1', title: '数据清洗 AI 助手' })
    expect(screen.getByText('清洗数据导出 · 售后清洗库')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '下载 Markdown (.md)' })).toBeInTheDocument()
  })
})
