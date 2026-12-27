import { useState } from 'react'
import { Input } from '../Input'
import {
  useCredentialStatusQuery,
  useDeleteCredential,
  useSaveCredential,
} from '../../hooks/useLlmCredential'
import { DEMO_MODAL_NOTICE } from '../../lib/demoAccount'
import { CREDENTIAL_LABEL_CLASS, ProviderCredentialPanel } from './ProviderCredentialPanel'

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

/**
 * 模型 API Key 面板（支持 DeepSeek 及任意 OpenAI 兼容第三方模型服务）。
 * Key 只存在于组件 state，关闭/保存成功即清空，不写任何 storage。
 */
export function LlmKeyPanel({ isDemo = false }) {
  const [baseUrl, setBaseUrl] = useState('')
  const [model, setModel] = useState('')
  const [apiKey, setApiKey] = useState('')
  const { data: status } = useCredentialStatusQuery()
  const saveMutation = useSaveCredential()
  const deleteMutation = useDeleteCredential()

  return (
    <ProviderCredentialPanel
      intro="支持 DeepSeek、通义千问、火山方舟、硅基流动、智谱、OpenAI 等任意 OpenAI 兼容模型服务；Key 仅加密保存在本系统，不会明文回显。"
      notice={
        isDemo ? (
          <p className="mb-3 rounded bg-amber-50 px-3 py-2 text-xs text-amber-700">
            {DEMO_MODAL_NOTICE}
          </p>
        ) : null
      }
      status={status}
      saveMutation={saveMutation}
      deleteMutation={deleteMutation}
      deleteConfirmTitle="从服务器删除这个 Key？"
      deleteConfirmDesc="删除后服务器上不再保留该 Key，AI 功能将不可用，直到重新配置。"
      deleteButtonLabel="删除 Key"
      renderStatusHeader={s => <span className="font-mono text-gray-900">{s.key_hint}</span>}
      renderStatusMeta={s => (
        <>
          <span>model {s.model || '默认模型'}</span>
          <span className="truncate">{s.base_url || 'DeepSeek 官方默认'}</span>
          <span>
            已加密存储在服务器
            {s.verified_at ? ` · 验证于 ${new Date(s.verified_at).toLocaleString()}` : ''}
          </span>
        </>
      )}
      presets={LLM_PRESETS}
      isPresetActive={preset => baseUrl === preset.baseUrl && model === preset.model}
      onSelectPreset={preset => {
        setBaseUrl(preset.baseUrl)
        setModel(preset.model)
      }}
      fields={
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="llm-base-url" className={CREDENTIAL_LABEL_CLASS}>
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
            <label htmlFor="llm-model" className={CREDENTIAL_LABEL_CLASS}>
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
      }
      apiKeyInputId="llm-api-key"
      apiKey={apiKey}
      onApiKeyChange={setApiKey}
      apiKeyHelperText={status?.configured ? '输入新的配置可直接覆盖现有模型与 Key' : undefined}
      toggleKeyLabels={{ show: '显示 API Key', hide: '隐藏 API Key' }}
      canSave={apiKey.trim().length >= 8}
      onSave={() =>
        saveMutation.mutateAsync({
          apiKey: apiKey.trim(),
          baseUrl: baseUrl.trim() || null,
          model: model.trim() || null,
        })
      }
    />
  )
}
