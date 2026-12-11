import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ExternalTargetsPanel } from './ExternalTargetsPanel'
import {
  createRagTarget,
  deleteRagTarget,
  getRagTarget,
  listRagTargetPresets,
  listRagTargets,
  testRagTarget,
  testRagTargetDraft,
  updateRagTarget,
} from '../../api/ragTargets'

vi.mock('../../api/ragTargets', () => ({
  listRagTargetPresets: vi.fn(),
  listRagTargets: vi.fn(),
  getRagTarget: vi.fn(),
  createRagTarget: vi.fn(),
  updateRagTarget: vi.fn(),
  deleteRagTarget: vi.fn(),
  testRagTargetDraft: vi.fn(),
  testRagTarget: vi.fn(),
}))

const TARGET = {
  id: 'target-1',
  name: '售后客服 Bot',
  description: 'Dify 预发',
  env_tag: 'staging',
  preset_type: 'dify',
  endpoint_url: 'https://bot.example.com/v1/chat-messages',
  http_method: 'POST',
  response_format: 'json',
  answer_path: 'answer',
  contexts_path: 'metadata.retriever_resources',
  request_template: { query: '{{query}}', response_mode: 'blocking' },
  timeout_seconds: 30,
  max_retries: 1,
  header_keys_preview: [{ key: 'Authorization', masked: 'Bearer ****1234' }],
  detected_capability: 'graybox',
  last_tested_at: '2026-12-10T10:00:00Z',
  last_test_status: 'ok',
}

function renderPanel(canWrite = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  return render(
    <QueryClientProvider client={client}>
      <ExternalTargetsPanel canWrite={canWrite} />
    </QueryClientProvider>
  )
}

describe('ExternalTargetsPanel & RagTargetModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    listRagTargetPresets.mockResolvedValue([
      {
        preset_type: 'dify',
        label: 'Dify 对话型应用',
        description: 'Dify Chat API',
        http_method: 'POST',
        request_template: { query: '{{query}}', response_mode: 'blocking' },
        response_format: 'json',
        answer_path: 'answer',
        contexts_path: 'metadata.retriever_resources',
        header_hints: ['Authorization: Bearer app-...'],
      },
      {
        preset_type: 'custom',
        label: '自定义 HTTP',
        description: '自定义配置',
        http_method: 'POST',
        request_template: { query: '{{query}}' },
        response_format: 'json',
        answer_path: 'answer',
        contexts_path: null,
        header_hints: [],
      },
    ])
    listRagTargets.mockResolvedValue({
      items: [TARGET],
      pagination: { page: 1, limit: 50, total: 1, pages: 1 },
    })
    getRagTarget.mockResolvedValue(TARGET)
    testRagTarget.mockResolvedValue({
      ok: true,
      detected_capability: 'graybox',
      latency_ms: 120,
      http_status: 200,
      answer: '支持 7 天退货',
      context_count: 2,
    })
    testRagTargetDraft.mockResolvedValue({
      ok: true,
      detected_capability: 'blackbox',
      latency_ms: 88,
      http_status: 200,
      answer: '您好，请问有什么可以帮您？',
      context_count: 0,
    })
    createRagTarget.mockResolvedValue({ ...TARGET, id: 'target-2', name: '新增目标' })
    updateRagTarget.mockResolvedValue({ ...TARGET, name: '更新后目标' })
    deleteRagTarget.mockResolvedValue()
  })

  it('列表展示目标并支持试跑与删除', async () => {
    const user = userEvent.setup()
    renderPanel(true)

    expect(await screen.findByText('售后客服 Bot')).toBeInTheDocument()
    expect(screen.getByText('灰盒（含引用片段）')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '试跑' }))
    await waitFor(() => expect(testRagTarget).toHaveBeenCalledWith('target-1', {}))
    expect(await screen.findByText(/试跑成功（120 ms，引用 2 条/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '删除' }))
    await user.click(await screen.findByRole('button', { name: '确认删除' }))
    await waitFor(() => expect(deleteRagTarget).toHaveBeenCalledWith('target-1'))
  })

  it('新建弹窗支持保存前试跑定性与创建目标', async () => {
    const user = userEvent.setup()
    renderPanel(true)
    await screen.findByText('售后客服 Bot')

    await user.click(screen.getByRole('button', { name: '新建被测目标' }))
    await user.type(await screen.findByLabelText('名称'), '客户生产网关')
    await user.type(screen.getByLabelText('接口 URL'), 'https://api.example.com/v1/rag')

    await user.click(screen.getByRole('button', { name: '试跑当前配置' }))
    await waitFor(() => expect(testRagTargetDraft).toHaveBeenCalled())
    expect(await screen.findByText(/黑盒（仅答复）/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '创建被测目标' }))
    await waitFor(() =>
      expect(createRagTarget).toHaveBeenCalledWith(
        expect.objectContaining({
          name: '客户生产网关',
          endpoint_url: 'https://api.example.com/v1/rag',
        })
      )
    )
  })
})
