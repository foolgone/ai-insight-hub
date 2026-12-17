import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import * as copilotApi from '../api/copilot'
import { notify } from '../lib/toast'
import {
  copilotKeys,
  useCancelCopilotAction,
  useClearCopilotSession,
  useCopilotConfigQuery,
  useCopilotSessionQuery,
  useConfirmCopilotAction,
  useUpdateCopilotConfig,
} from './useCopilot'

vi.mock('../api/copilot', () => ({
  getCopilotConfig: vi.fn(),
  updateCopilotConfig: vi.fn(),
  getCopilotSession: vi.fn(),
  clearCopilotSession: vi.fn(),
  confirmCopilotAction: vi.fn(),
  cancelCopilotAction: vi.fn(),
}))

vi.mock('../lib/toast', () => ({
  notify: {
    success: vi.fn(),
    error: vi.fn(),
  },
}))

function createWrapper(client) {
  return function Wrapper({ children }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>
  }
}

describe('useCopilot hooks', () => {
  let queryClient

  beforeEach(() => {
    vi.clearAllMocks()
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
    })
  })

  it('copilotKeys 构建配置与作用域查询键', () => {
    expect(copilotKeys.all).toEqual(['copilot'])
    expect(copilotKeys.config()).toEqual(['copilot', 'config'])
    expect(copilotKeys.session('rag_run', 'r1')).toEqual([
      'copilot',
      'session',
      'rag_run',
      'r1',
      '',
    ])
    expect(copilotKeys.session('rag_run', 'r1', 'r0')).toEqual([
      'copilot',
      'session',
      'rag_run',
      'r1',
      'r0',
    ])
  })

  it('查询与保存 Copilot 配置并更新缓存与提示', async () => {
    const config = { sample_limit: 20, max_steps: 6 }
    const updated = { sample_limit: 30, max_steps: 8 }
    copilotApi.getCopilotConfig.mockResolvedValueOnce(config)
    copilotApi.updateCopilotConfig.mockResolvedValueOnce(updated)
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries')

    const { result } = renderHook(
      () => ({
        query: useCopilotConfigQuery(),
        mutation: useUpdateCopilotConfig(),
      }),
      { wrapper: createWrapper(queryClient) }
    )

    await waitFor(() => expect(result.current.query.data).toEqual(config))

    await act(async () => {
      await result.current.mutation.mutateAsync({ sample_limit: 30, max_steps: 8 })
    })

    expect(copilotApi.updateCopilotConfig).toHaveBeenCalledWith(
      { sample_limit: 30, max_steps: 8 },
      expect.anything()
    )
    expect(queryClient.getQueryData(copilotKeys.config())).toEqual(updated)
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: copilotKeys.all })
    expect(notify.success).toHaveBeenCalledWith('AI 助手配置已保存')
  })

  it('查询并清空作用域会话历史', async () => {
    const sessionPayload = {
      session_id: 's1',
      messages: [{ id: 'm1', role: 'user', content: 'hi' }],
    }
    copilotApi.getCopilotSession.mockResolvedValueOnce(sessionPayload)
    copilotApi.clearCopilotSession.mockResolvedValueOnce(undefined)
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries')

    const { result } = renderHook(
      () => ({
        session: useCopilotSessionQuery('rag_run', 'run-1', { compareRunId: 'run-0' }),
        clear: useClearCopilotSession('rag_run', 'run-1'),
      }),
      { wrapper: createWrapper(queryClient) }
    )

    await waitFor(() => expect(result.current.session.data).toEqual(sessionPayload))
    expect(copilotApi.getCopilotSession).toHaveBeenCalledWith('rag_run', 'run-1', {
      compareRunId: 'run-0',
    })

    await act(async () => {
      await result.current.clear.mutateAsync()
    })

    expect(copilotApi.clearCopilotSession).toHaveBeenCalledWith('rag_run', 'run-1')
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: copilotKeys.all })
    expect(notify.success).toHaveBeenCalledWith('对话记录已清空')
  })

  it('确认执行与取消 HITL 动作卡片后刷新关联查询并提示', async () => {
    copilotApi.confirmCopilotAction.mockResolvedValueOnce({ status: 'executed' })
    copilotApi.cancelCopilotAction.mockResolvedValueOnce({ status: 'cancelled' })
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries')

    const { result } = renderHook(
      () => ({
        confirm: useConfirmCopilotAction(),
        cancel: useCancelCopilotAction(),
      }),
      { wrapper: createWrapper(queryClient) }
    )

    await act(async () => {
      await result.current.confirm.mutateAsync({ actionId: 'a1', payloadOverride: { top_k: 8 } })
    })
    expect(copilotApi.confirmCopilotAction).toHaveBeenCalledWith('a1', { top_k: 8 })
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['rag-evaluations'] })
    expect(notify.success).toHaveBeenCalledWith('动作已执行')

    await act(async () => {
      await result.current.cancel.mutateAsync('a2')
    })
    expect(copilotApi.cancelCopilotAction).toHaveBeenCalledWith('a2')
    expect(notify.success).toHaveBeenCalledWith('已取消该建议动作')
  })
})
