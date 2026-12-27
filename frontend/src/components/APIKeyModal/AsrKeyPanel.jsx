import { useState } from 'react'
import { Input } from '../Input'
import { Select } from '../Select'
import {
  useAsrCredentialStatusQuery,
  useDeleteAsrCredential,
  useSaveAsrCredential,
} from '../../hooks/useAsrCredential'
import { CREDENTIAL_LABEL_CLASS, ProviderCredentialPanel } from './ProviderCredentialPanel'

const LANGUAGE_OPTIONS = [
  { label: '中文', value: 'zh' },
  { label: '英文', value: 'en' },
  { label: '粤语', value: 'yue' },
  { label: '日文', value: 'ja' },
  { label: '韩文', value: 'ko' },
  { label: '自动识别', value: 'auto' },
]

const ASR_PRESETS = [
  {
    key: 'qwen',
    label: '通义千问 Qwen3-ASR',
    baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model: 'qwen3-asr-flash',
    language: 'zh',
  },
  {
    key: 'siliconflow',
    label: 'SiliconFlow',
    baseUrl: 'https://api.siliconflow.cn/v1',
    model: 'FunAudioLLM/SenseVoiceSmall',
    language: 'zh',
  },
  {
    key: 'openai',
    label: 'OpenAI Whisper',
    baseUrl: 'https://api.openai.com/v1',
    model: 'whisper-1',
    language: 'zh',
  },
  {
    key: 'groq',
    label: 'Groq Whisper',
    baseUrl: 'https://api.groq.com/openai/v1',
    model: 'whisper-large-v3-turbo',
    language: 'zh',
  },
]

/**
 * 语音转写（ASR）配置面板：地址 / Key / 模型 / 语言全部由用户填写，
 * 加密存服务端（与模型 API Key 同一套凭据表），保存前服务端会真调一次转写接口。
 */
export function AsrKeyPanel() {
  const [baseUrl, setBaseUrl] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [model, setModel] = useState('')
  const [language, setLanguage] = useState('zh')

  const { data: status } = useAsrCredentialStatusQuery()
  const saveMutation = useSaveAsrCredential()
  const deleteMutation = useDeleteAsrCredential()

  return (
    <ProviderCredentialPanel
      intro={
        <>
          用于把通话录音/视频转成文字，再进入清洗与评估。按模型名自动识别两类接口： OpenAI 标准的
          <span className="mx-1 font-mono text-[12px] text-gray-900">/audio/transcriptions</span>
          （OpenAI / Groq / SiliconFlow / 自建），以及千问 Qwen3-ASR 的
          <span className="mx-1 font-mono text-[12px] text-gray-900">/chat/completions</span>
          （模型填 qwen3-asr-flash）。Key 加密保存在本系统，不会明文回显。
        </>
      }
      status={status}
      saveMutation={saveMutation}
      deleteMutation={deleteMutation}
      deleteConfirmTitle="从服务器删除语音转写配置？"
      deleteConfirmDesc="删除后服务器上不再保留该 Key 与服务地址，音视频上传将被拒绝，直到重新配置。"
      deleteButtonLabel="删除配置"
      renderStatusHeader={s => (
        <span className="truncate font-mono text-[12px] text-gray-900">{s.base_url}</span>
      )}
      renderStatusMeta={s => (
        <>
          <span>model {s.model}</span>
          <span>lang {s.language || 'zh'}</span>
          <span>key {s.key_hint}</span>
          {s.verified_at ? <span>验证于 {new Date(s.verified_at).toLocaleString()}</span> : null}
        </>
      )}
      presets={ASR_PRESETS}
      isPresetActive={preset => baseUrl === preset.baseUrl && model === preset.model}
      onSelectPreset={preset => {
        setBaseUrl(preset.baseUrl)
        setModel(preset.model)
        setLanguage(preset.language)
      }}
      fields={
        <>
          <div>
            <label htmlFor="asr-base-url" className={CREDENTIAL_LABEL_CLASS}>
              服务地址
            </label>
            <Input
              id="asr-base-url"
              value={baseUrl}
              onChange={setBaseUrl}
              placeholder="https://api.siliconflow.cn/v1"
              helperText="必须以 https:// 开头，填到 /v1 这一层；千问填 https://dashscope.aliyuncs.com/compatible-mode/v1"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="asr-model" className={CREDENTIAL_LABEL_CLASS}>
                模型
              </label>
              <Input
                id="asr-model"
                value={model}
                onChange={setModel}
                placeholder="whisper-1"
                helperText="whisper-1 / qwen3-asr-flash（自动走千问接口）"
              />
            </div>
            <div>
              <label htmlFor="asr-language" className={CREDENTIAL_LABEL_CLASS}>
                识别语言
              </label>
              <Select
                id="asr-language"
                ariaLabel="识别语言"
                options={LANGUAGE_OPTIONS}
                value={language}
                onChange={setLanguage}
              />
            </div>
          </div>
        </>
      }
      apiKeyInputId="asr-api-key"
      apiKey={apiKey}
      onApiKeyChange={setApiKey}
      toggleKeyLabels={{ show: '显示转写 Key', hide: '隐藏转写 Key' }}
      footerNote={
        <p className="mt-3 text-xs text-gray-500">
          建议上传双声道通话录音（左声道客户 / 右声道坐席），可自动配对成一轮问答；
          单声道会转成整段文本并标记说话人未知。
        </p>
      }
      canSave={baseUrl.trim().length > 0 && apiKey.trim().length >= 8 && model.trim().length > 0}
      onSave={() =>
        saveMutation.mutateAsync({
          baseUrl: baseUrl.trim(),
          apiKey: apiKey.trim(),
          model: model.trim(),
          language,
        })
      }
    />
  )
}
