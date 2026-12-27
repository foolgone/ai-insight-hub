import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import Settings from './index'
import {
  createOAuthBindUrl,
  fetchAccountIdentities,
  fetchOAuthProviders,
  setOrChangePassword,
  unbindOAuthIdentity,
} from '../../api/auth'
import { createApiKey, listApiKeys, revokeApiKey } from '../../api/apiKeys'
import { useAuthStore } from '../../stores/authStore'

vi.mock('../../api/apiKeys', () => ({
  listApiKeys: vi.fn(),
  createApiKey: vi.fn(),
  revokeApiKey: vi.fn(),
}))

vi.mock('../../api/auth', () => ({
  fetchAccountIdentities: vi.fn(),
  fetchOAuthProviders: vi.fn(),
  createOAuthBindUrl: vi.fn(),
  unbindOAuthIdentity: vi.fn(),
  setOrChangePassword: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
}))

vi.mock('../../hooks/useLlmCredential', () => ({
  useCredentialStatusQuery: () => ({ data: { byok_enabled: true, configured: false } }),
  useSaveCredential: () => ({ mutateAsync: vi.fn(), isPending: false, error: null }),
  useDeleteCredential: () => ({ mutateAsync: vi.fn(), isPending: false, error: null }),
}))

vi.mock('../../hooks/useAsrCredential', () => ({
  useAsrCredentialStatusQuery: () => ({ data: { asr_enabled: true, configured: false } }),
  useSaveAsrCredential: () => ({ mutateAsync: vi.fn(), isPending: false, error: null }),
  useDeleteAsrCredential: () => ({ mutateAsync: vi.fn(), isPending: false, error: null }),
}))

const updateCopilotMock = vi.fn()

vi.mock('../../hooks/useCopilot', () => ({
  useCopilotConfigQuery: () => ({
    data: {
      cleaning: {
        enabled: true,
        mode: 'readonly',
        custom_instructions: '',
        quick_prompts: ['总结清洗质量'],
      },
      rag_evaluation: {
        enabled: true,
        mode: 'readonly',
        custom_instructions: '',
        quick_prompts: ['给出 Top 3 优化方案'],
      },
      sample_limit: 20,
      max_steps: 6,
    },
    isLoading: false,
  }),
  useUpdateCopilotConfig: () => ({ mutateAsync: updateCopilotMock, isPending: false }),
}))

const USER = { id: 'u1', email: 'dev@example.com', name: 'Dev', role: 'user' }

function renderSettings(path = '/settings') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/settings" element={<Settings />} />
      </Routes>
    </MemoryRouter>
  )
}

describe('Settings', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAuthStore.setState({ user: USER, remember: true })
    fetchOAuthProviders.mockResolvedValue({
      providers: [{ provider: 'github', name: 'GitHub' }],
    })
    listApiKeys.mockResolvedValue([])
  })

  afterEach(() => {
    useAuthStore.setState({ user: null, remember: false })
  })

  it('无密码且仅绑定一个第三方账号时禁用解绑，并允许无旧密码直接设置密码', async () => {
    fetchAccountIdentities.mockResolvedValue({
      has_password: false,
      email: 'dev@example.com',
      is_verified: true,
      identities: [
        {
          id: 'id1',
          provider: 'github',
          provider_username: 'octocat',
          provider_email: 'dev@example.com',
        },
      ],
    })
    setOrChangePassword.mockResolvedValue({ message: 'ok' })

    const user = userEvent.setup()
    renderSettings()

    expect(await screen.findByText('已绑定：octocat')).toBeInTheDocument()
    expect(screen.getByText('请先设置密码后再解绑唯一登录方式')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '解绑' })).toBeDisabled()

    // 未设置密码时不显示「当前密码」输入框
    expect(screen.queryByLabelText('当前密码')).not.toBeInTheDocument()
    await user.type(screen.getByLabelText('新密码'), 'NewSecret123!')
    await user.type(screen.getByLabelText('确认新密码'), 'NewSecret123!')
    await user.click(screen.getByRole('button', { name: '设置密码' }))

    expect(setOrChangePassword).toHaveBeenCalledWith({
      current_password: undefined,
      new_password: 'NewSecret123!',
    })
  })

  it('已设置密码时允许解绑第三方账号', async () => {
    fetchAccountIdentities.mockResolvedValue({
      has_password: true,
      email: 'dev@example.com',
      is_verified: true,
      identities: [
        {
          id: 'id1',
          provider: 'github',
          provider_username: 'octocat',
          provider_email: 'dev@example.com',
        },
      ],
    })
    unbindOAuthIdentity.mockResolvedValue({ message: 'ok' })

    const user = userEvent.setup()
    renderSettings()

    const unbindBtn = await screen.findByRole('button', { name: '解绑' })
    expect(unbindBtn).not.toBeDisabled()
    await user.click(unbindBtn)

    expect(unbindOAuthIdentity).toHaveBeenCalledWith('github')
  })

  it('未绑定 GitHub 时可发起绑定流程', async () => {
    fetchAccountIdentities.mockResolvedValue({
      has_password: true,
      email: 'dev@example.com',
      is_verified: true,
      identities: [],
    })
    createOAuthBindUrl.mockResolvedValue({
      authorize_url: 'https://github.com/login/oauth/authorize?state=xyz',
    })
    const assignMock = vi.fn()
    vi.stubGlobal('location', { ...window.location, assign: assignMock })

    const user = userEvent.setup()
    renderSettings()

    const bindBtn = await screen.findByRole('button', { name: /绑定 GitHub/ })
    await user.click(bindBtn)

    expect(createOAuthBindUrl).toHaveBeenCalledWith('github')
    expect(assignMock).toHaveBeenCalledWith('https://github.com/login/oauth/authorize?state=xyz')
    vi.unstubAllGlobals()
  })

  it('可切换至「模型与语音凭据」标签页并同时展示 LLM 与 ASR 卡片', async () => {
    fetchAccountIdentities.mockResolvedValue({
      has_password: true,
      email: 'dev@example.com',
      is_verified: true,
      identities: [],
    })
    const user = userEvent.setup()
    renderSettings()

    const credTab = await screen.findByRole('tab', { name: '模型与语音凭据' })
    await user.click(credTab)

    expect(screen.getByRole('heading', { name: '模型 API Key（OpenAI 兼容）' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '语音转写（ASR）' })).toBeInTheDocument()
  })

  it('可切换至「AI 助手配置」标签页并保存模块设置', async () => {
    fetchAccountIdentities.mockResolvedValue({
      has_password: true,
      email: 'dev@example.com',
      is_verified: true,
      identities: [],
    })
    updateCopilotMock.mockResolvedValueOnce({})
    const user = userEvent.setup()
    renderSettings()

    await user.click(await screen.findByRole('tab', { name: 'AI 助手配置' }))
    expect(screen.getByRole('heading', { name: '平台 AI 助手配置' })).toBeInTheDocument()
    expect(screen.getByText('数据清洗助手')).toBeInTheDocument()
    expect(screen.getByText('RAG 评测调优助手')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '保存 AI 助手配置' }))
    expect(updateCopilotMock).toHaveBeenCalledTimes(1)
  })

  it('可切换至「API 密钥（CI/CD）」标签页并完成创建、展示一次性明文与吊销', async () => {
    fetchAccountIdentities.mockResolvedValue({
      has_password: true,
      email: 'dev@example.com',
      is_verified: true,
      identities: [],
    })
    const createdKey = {
      id: 'k1',
      name: 'GitHub Gate',
      key_prefix: 'aiih_live_Ab12',
      raw_key: 'aiih_live_Ab12_secret_once',
      scopes: ['rag:read', 'rag:eval'],
      is_active: true,
      usage_count: 0,
      last_used_at: null,
      expires_at: '2027-03-27T00:00:00',
    }
    listApiKeys
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([{ ...createdKey, raw_key: undefined }])
      .mockResolvedValueOnce([{ ...createdKey, raw_key: undefined, is_active: false }])
    createApiKey.mockResolvedValueOnce(createdKey)
    revokeApiKey.mockResolvedValueOnce(undefined)

    const user = userEvent.setup()
    renderSettings()

    await user.click(await screen.findByRole('tab', { name: 'API 密钥（CI/CD）' }))
    expect(screen.getByRole('heading', { name: 'API 密钥（CI/CD）' })).toBeInTheDocument()

    // 空名称拦截校验
    await user.click(screen.getByRole('button', { name: '创建 API 密钥' }))
    expect(screen.getByRole('alert')).toHaveTextContent('请输入密钥名称')

    // 勾选/调整 Scope 与有效期
    await user.type(screen.getByLabelText('密钥名称'), 'GitHub Gate')
    await user.selectOptions(screen.getByLabelText('有效期'), '30')
    await user.click(screen.getByLabelText(/dataset:read/))
    await user.click(screen.getByRole('button', { name: '创建 API 密钥' }))

    expect(createApiKey).toHaveBeenCalledWith({
      name: 'GitHub Gate',
      scopes: ['rag:read', 'rag:eval', 'dataset:read'],
      expires_in_days: 30,
    })
    expect(await screen.findByText('aiih_live_Ab12_secret_once')).toBeInTheDocument()
    expect(screen.getByText('aiih_live_Ab12…')).toBeInTheDocument()

    // 复制一次性明文并关闭提示横幅
    const writeText = vi.fn().mockResolvedValueOnce(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    })
    await user.click(screen.getByRole('button', { name: '复制密钥' }))
    expect(writeText).toHaveBeenCalledWith('aiih_live_Ab12_secret_once')
    await user.click(screen.getByRole('button', { name: '已保存，关闭' }))
    expect(screen.queryByText('aiih_live_Ab12_secret_once')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '吊销' }))
    expect(revokeApiKey).toHaveBeenCalledWith('k1')
    expect(await screen.findByText('已吊销')).toBeInTheDocument()
  })
})
