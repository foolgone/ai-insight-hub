import { useState } from 'react'
import { Input } from '../Input'
import { Button } from '../Button'
import {
  useCredentialStatusQuery,
  useDeleteCredential,
  useSaveCredential,
} from '../../hooks/useLlmCredential'
import { getErrorMessage } from '../../lib/errorMessages'
import { DEMO_MODAL_NOTICE } from '../../lib/demoAccount'

const LLM_PRESETS = [
  {
    key: 'deepseek',
    label: 'DeepSeek 官方',
    baseUrl: 'https://api.deepseek.com',
    model: 'deepseek-chat',
  },
  {
    key: 'qwen',
    label: '通义千问 DashScope',
    baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model: 'qwen-plus',
  },
  {
    key: 'ark',
    label: '火山方舟 Ark',
    baseUrl: 'https://ark.cn-beijing.volces.com/api/v3',
    model: 'doubao-1-5-pro-32k-250115',
  },
  {
    key: 'siliconflow',
    label: '硅基流动 SiliconFlow',
    baseUrl: 'https://api.siliconflow.cn/v1',
    model: 'deepseek-ai/DeepSeek-V3',
  },
  {
    key: 'zhipu',
    label: '智谱 GLM',
    baseUrl: 'https://open.bigmodel.cn/api/paas/v4',
    model: 'glm-4-flash',
  },
  {
    key: 'openai',
    label: 'OpenAI',
    baseUrl: 'https://api.openai.com/v1',
    model: 'gpt-4o-mini',
  },
  {
    key: 'openrouter',
    label: 'OpenRouter',
    baseUrl: 'https://openrouter.ai/api/v1',
    model: 'openai/gpt-4o-mini',
  },
]

const LABEL_CLASS = 'mb-1 block font-mono text-[10px] uppercase tracking-[0.14em] text-gray-500'

/**
 * 模型 API Key 面板（支持 DeepSeek 及任意 OpenAI 兼容第三方模型服务）。
 * Key 只存在于组件 state，关闭/保存成功即清空，不写任何 storage。
 */
export function LlmKeyPanel({ isDemo = false }) {
  const [baseUrl, setBaseUrl] = useState('')
  const [model, setModel] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [showKey, setShowKey] = useState(false)
  const [confirmingDelete, setConfirmingDelete] = useState(false)
  const { data: status } = useCredentialStatusQuery()
  const saveMutation = useSaveCredential()
  const deleteMutation = useDeleteCredential()

  const handleSave = async () => {
    try {
      await saveMutation.mutateAsync({
        apiKey: apiKey.trim(),
        baseUrl: baseUrl.trim() || null,
        model: model.trim() || null,
      })
      setApiKey('')
    } catch {
      // 错误就地展示（保留输入便于修正）
    }
  }

  const handleDelete = async () => {
    try {
      await deleteMutation.mutateAsync()
      setApiKey('')
      setShowKey(false)
      setConfirmingDelete(false)
    } catch {
      // 失败文案在状态卡下方展示
    }
  }

  return (
    <div>
      <p className="mb-3 text-sm text-gray-600">
        支持 DeepSeek、通义千问、火山方舟、硅基流动、智谱、OpenAI 等任意 OpenAI
        兼容模型服务；Key 仅加密保存在本系统，不会明文回显。
      </p>

      {isDemo ? (
        <p className="mb-3 rounded bg-amber-50 px-3 py-2 text-xs text-amber-700">
          {DEMO_MODAL_NOTICE}
        </p>
      ) : null}

      {status?.configured ? (
        confirmingDelete ? (
          <div className="mb-4 border border-error-200 bg-error-50 px-3 py-2.5">
            <p className="text-sm font-medium text-error-700">从服务器删除这个 Key？</p>
            <p className="mt-1 text-xs text-error-600">
              删除后服务器上不再保留该 Key，AI 功能将不可用，直到重新配置。
            </p>
            <div className="mt-2.5 flex gap-2">
              <Button
                variant="danger"
                size="sm"
                loading={deleteMutation.isPending}
                onClick={handleDelete}
              >
                确认删除
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={deleteMutation.isPending}
                onClick={() => setConfirmingDelete(false)}
              >
                取消
              </Button>
            </div>
          </div>
        ) : (
          <div className="mb-4 border border-gray-200 bg-gray-50 px-3 py-2.5">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <span className="font-mono text-gray-900">{status.key_hint}</span>
                  <span
                    className={
                      status.status === 'active'
                        ? 'bg-green-100 px-2 py-0.5 text-[11px] text-green-700'
                        : 'bg-red-100 px-2 py-0.5 text-[11px] text-red-700'
                    }
                  >
                    {status.status === 'active' ? '正常' : '无效'}
                  </span>
                </div>
                <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-gray-500">
                  <span>model {status.model || '默认模型'}</span>
                  <span className="truncate">{status.base_url || 'DeepSeek 官方默认'}</span>
                  <span>
                    已加密存储在服务器
                    {status.verified_at
                      ? ` · 验证于 ${new Date(status.verified_at).toLocaleString()}`
                      : ''}
                  </span>
                </p>
              </div>
              <Button
                variant="danger"
                size="sm"
                className="shrink-0"
                onClick={() => setConfirmingDelete(true)}
              >
                删除 Key
              </Button>
            </div>
          </div>
        )
      ) : null}

      {deleteMutation.error ? (
        <p className="mb-3 text-xs text-error-600">{getErrorMessage(deleteMutation.error)}</p>
      ) : null}

      <div className="space-y-3">
        <div>
          <span className={LABEL_CLASS}>服务商预设（一键填充地址与推荐模型）</span>
          <div className="flex flex-wrap gap-1.5">
            {LLM_PRESETS.map(preset => {
              const active = baseUrl === preset.baseUrl && model === preset.model
              return (
                <button
                  key={preset.key}
                  type="button"
                  onClick={() => {
                    setBaseUrl(preset.baseUrl)
                    setModel(preset.model)
                  }}
                  className={
                    active
                      ? 'rounded border border-primary-600 bg-primary-50 px-2.5 py-1 text-xs font-medium text-primary-700'
                      : 'rounded border border-gray-200 bg-white px-2.5 py-1 text-xs text-gray-700 transition-colors hover:border-gray-400 hover:bg-gray-50'
                  }
                >
                  {preset.label}
                </button>
              )
            })}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="llm-base-url" className={LABEL_CLASS}>
              服务地址（Base URL，留空默认 DeepSeek 官方）
            </label>
            <Input
              id="llm-base-url"
              value={baseUrl}
              onChange={setBaseUrl}
              placeholder="https://api.deepseek.com"
              helperText="OpenAI 兼容根地址，如 .../v1（可留空）"
            />
          </div>
          <div>
            <label htmlFor="llm-model" className={LABEL_CLASS}>
              模型名称（Model，留空使用系统默认）
            </label>
            <Input
              id="llm-model"
              value={model}
              onChange={setModel}
              placeholder="deepseek-chat"
              helperText="如 qwen-plus / gpt-4o-mini / 接入点 ID"
            />
          </div>
        </div>

        <div>
          <label htmlFor="llm-api-key" className={LABEL_CLASS}>
            API Key
          </label>
          <div className="flex items-start gap-2">
            <Input
              id="llm-api-key"
              type={showKey ? 'text' : 'password'}
              value={apiKey}
              onChange={setApiKey}
              placeholder="sk-xxxxxxxxxxxxxxxx"
              autoComplete="new-password"
              helperText={status?.configured ? '输入新的配置可直接覆盖现有模型与 Key' : undefined}
              error={saveMutation.error ? getErrorMessage(saveMutation.error) : undefined}
            />
            <Button
              variant="outline"
              size="md"
              aria-label={showKey ? '隐藏 API Key' : '显示 API Key'}
              onClick={() => setShowKey(value => !value)}
            >
              {showKey ? '隐藏' : '显示'}
            </Button>
          </div>
        </div>
      </div>

      <footer className="mt-6 flex flex-col-reverse gap-2 border-t border-gray-100 pt-4 sm:flex-row sm:justify-end">
        <Button
          size="sm"
          loading={saveMutation.isPending}
          disabled={apiKey.trim().length < 8}
          onClick={handleSave}
        >
          验证并保存
        </Button>
      </footer>
    </div>
  )
}
