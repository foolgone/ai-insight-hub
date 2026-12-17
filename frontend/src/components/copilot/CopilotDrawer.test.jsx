import { describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { CopilotDrawer } from './CopilotDrawer'
import { streamCopilotMessage } from '../../api/copilot'

const clearMutateAsync = vi.fn()

let sessionMock = {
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

vi.mock('../../hooks/useCopilot', () => ({
  copilotKeys: {
    all: ['copilot'],
    session: (t, id, c) => ['copilot', 'session', t, id, c || ''],
  },
  useCopilotSessionQuery: () => ({ data: sessionMock, isLoading: false }),
  useClearCopilotSession: () => ({ mutateAsync: clearMutateAsync, isPending: false }),
}))

vi.mock('../../api/copilot', () => ({
  streamCopilotMessage: vi.fn(),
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
  it('空会话时展示黑盒边界标识与快捷提问，点击即可流式推送工具步骤和证据跳转', async () => {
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

    // 切到带持久化消息的视图验证历史记录渲染与点击证据跳转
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
    await user.click(screen.getByRole('button', { name: 'Q-001 · C=0.20' }))
    expect(onCitationClick).toHaveBeenCalledWith(citation)
  })
})
