import { useEffect, useMemo, useState } from 'react'
import { LuFlaskConical, LuPlus, LuTrash2 } from 'react-icons/lu'
import { Badge } from '../Badge'
import { Button } from '../Button'
import { Input } from '../Input'
import { Modal } from '../Modal'
import { Select } from '../Select'
import { Textarea } from '../Textarea'
import {
  useCreateRagTarget,
  useRagTargetPresetsQuery,
  useRagTargetQuery,
  useTestRagTargetDraft,
  useUpdateRagTarget,
} from '../../hooks/useRagTargets'
import { getErrorMessage } from '../../lib/errorMessages'
import { targetCapabilityMeta } from '../../lib/ragEvaluation'

const ENV_OPTIONS = [
  { label: '预发（staging）', value: 'staging' },
  { label: '生产（production）', value: 'production' },
  { label: '开发（dev）', value: 'dev' },
]

const METHOD_OPTIONS = [
  { label: 'POST', value: 'POST' },
  { label: 'GET', value: 'GET' },
]

const FORMAT_OPTIONS = [
  { label: 'JSON 响应', value: 'json' },
  { label: 'SSE 流式响应', value: 'sse' },
]

const DEFAULT_TEMPLATE = '{\n  "query": "{{query}}"\n}'

/**
 * 新建 / 编辑第三方外部 RAG HTTP 被测目标，并支持保存前试跑定性（黑盒 / 灰盒）。
 */
export function RagTargetModal({ open, onClose, target = null, onSaved }) {
  const isEdit = Boolean(target?.id)
  const presetsQuery = useRagTargetPresetsQuery({ enabled: open })
  const detailQuery = useRagTargetQuery(target?.id, { enabled: open && isEdit })
  const createMutation = useCreateRagTarget()
  const updateMutation = useUpdateRagTarget()
  const testDraftMutation = useTestRagTargetDraft()

  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [envTag, setEnvTag] = useState('staging')
  const [presetType, setPresetType] = useState('custom')
  const [endpointUrl, setEndpointUrl] = useState('')
  const [httpMethod, setHttpMethod] = useState('POST')
  const [responseFormat, setResponseFormat] = useState('json')
  const [answerPath, setAnswerPath] = useState('answer')
  const [contextsPath, setContextsPath] = useState('')
  const [sseEventFilter, setSseEventFilter] = useState('')
  const [requestTemplateText, setRequestTemplateText] = useState(DEFAULT_TEMPLATE)
  const [timeoutSeconds, setTimeoutSeconds] = useState('30')
  const [maxRetries, setMaxRetries] = useState('1')
  const [headerRows, setHeaderRows] = useState([])
  const [headersTouched, setHeadersTouched] = useState(false)

  const [testQuery, setTestQuery] = useState('你好，请问退货政策是什么？')
  const [testResult, setTestResult] = useState(null)
  const [submitError, setSubmitError] = useState('')

  const presets = useMemo(() => presetsQuery.data || [], [presetsQuery.data])
  const presetOptions = useMemo(() => {
    if (presets.length === 0) {
      return [
        { label: '自定义 HTTP / JSON', value: 'custom' },
        { label: 'Dify 对话型应用', value: 'dify' },
        { label: 'FastGPT API', value: 'fastgpt' },
        { label: 'WeKnora 服务', value: 'weknora' },
        { label: 'OpenAI 兼容接口', value: 'openai_compatible' },
      ]
    }
    return presets.map(item => ({
      label: item.label || item.preset_type,
      value: item.preset_type,
    }))
  }, [presets])

  const activePreset = useMemo(
    () => presets.find(item => item.preset_type === presetType) || null,
    [presets, presetType]
  )

  const loadedDetail = detailQuery.data || target

  useEffect(() => {
    if (!open) return
    setTestResult(null)
    setSubmitError('')
    setHeadersTouched(false)
    setHeaderRows([])
    if (!isEdit) {
      setName('')
      setDescription('')
      setEnvTag('staging')
      setPresetType('custom')
      setEndpointUrl('')
      setHttpMethod('POST')
      setResponseFormat('json')
      setAnswerPath('answer')
      setContextsPath('')
      setSseEventFilter('')
      setRequestTemplateText(DEFAULT_TEMPLATE)
      setTimeoutSeconds('30')
      setMaxRetries('1')
      return
    }
    if (loadedDetail) {
      setName(loadedDetail.name || '')
      setDescription(loadedDetail.description || '')
      setEnvTag(loadedDetail.env_tag || 'staging')
      setPresetType(loadedDetail.preset_type || 'custom')
      setEndpointUrl(loadedDetail.endpoint_url || '')
      setHttpMethod(loadedDetail.http_method || 'POST')
      setResponseFormat(loadedDetail.response_format || 'json')
      setAnswerPath(loadedDetail.answer_path || 'answer')
      setContextsPath(loadedDetail.contexts_path || '')
      setSseEventFilter(loadedDetail.sse_event_filter || '')
      setRequestTemplateText(
        JSON.stringify(loadedDetail.request_template || { query: '{{query}}' }, null, 2)
      )
      setTimeoutSeconds(String(loadedDetail.timeout_seconds ?? 30))
      setMaxRetries(String(loadedDetail.max_retries ?? 1))
    }
  }, [open, isEdit, loadedDetail])

  const handlePresetChange = nextPresetType => {
    setPresetType(nextPresetType)
    const found = presets.find(item => item.preset_type === nextPresetType)
    if (!found) return
    setHttpMethod(found.http_method || 'POST')
    setResponseFormat(found.response_format || 'json')
    setAnswerPath(found.answer_path || 'answer')
    setContextsPath(found.contexts_path || '')
    setSseEventFilter(found.sse_event_filter || '')
    if (found.request_template) {
      setRequestTemplateText(JSON.stringify(found.request_template, null, 2))
    }
  }

  const buildPayload = ({ forDraftTest = false } = {}) => {
    if (!forDraftTest && !name.trim()) {
      throw new Error('请填写被测目标名称')
    }
    if (!endpointUrl.trim()) {
      throw new Error('请填写目标接口 URL')
    }
    if (!answerPath.trim()) {
      throw new Error('请填写 answer 提取路径')
    }
    let parsedTemplate
    try {
      parsedTemplate = requestTemplateText.trim() ? JSON.parse(requestTemplateText) : {}
      if (!parsedTemplate || typeof parsedTemplate !== 'object' || Array.isArray(parsedTemplate)) {
        throw new Error('请求体模板必须是 JSON 对象')
      }
    } catch (err) {
      throw new Error(`请求体模板 JSON 无效：${err?.message || '格式错误'}`)
    }

    const parsedTimeout = Number(timeoutSeconds)
    if (!Number.isFinite(parsedTimeout) || parsedTimeout < 1 || parsedTimeout > 180) {
      throw new Error('超时时间需在 1–180 秒之间')
    }
    const parsedRetries = Number(maxRetries)
    if (!Number.isInteger(parsedRetries) || parsedRetries < 0 || parsedRetries > 3) {
      throw new Error('重试次数需为 0–3 的整数')
    }

    const headersObj = {}
    for (const row of headerRows) {
      const k = row.key.trim()
      const v = row.value.trim()
      if (k && v) headersObj[k] = v
    }

    if (forDraftTest) {
      return {
        endpoint_url: endpointUrl.trim(),
        http_method: httpMethod,
        headers: headersObj,
        request_template: parsedTemplate,
        response_format: responseFormat,
        answer_path: answerPath.trim(),
        contexts_path: contextsPath.trim() || null,
        sse_event_filter: responseFormat === 'sse' ? sseEventFilter.trim() || null : null,
        timeout_seconds: parsedTimeout,
        query: testQuery.trim() || '你好，请问退货政策是什么？',
      }
    }

    const payload = {
      name: name.trim(),
      description: description.trim() || null,
      env_tag: envTag,
      preset_type: presetType,
      endpoint_url: endpointUrl.trim(),
      http_method: httpMethod,
      request_template: parsedTemplate,
      response_format: responseFormat,
      answer_path: answerPath.trim(),
      contexts_path: contextsPath.trim() || null,
      sse_event_filter: responseFormat === 'sse' ? sseEventFilter.trim() || null : null,
      timeout_seconds: parsedTimeout,
      max_retries: parsedRetries,
    }
    if (!isEdit || headersTouched) {
      payload.headers = headersObj
    }
    return payload
  }

  const handleTestDraft = async () => {
    setSubmitError('')
    setTestResult(null)
    try {
      const draftPayload = buildPayload({ forDraftTest: true })
      const res = await testDraftMutation.mutateAsync(draftPayload)
      setTestResult(res)
    } catch (err) {
      setSubmitError(getErrorMessage(err))
    }
  }

  const handleSave = async () => {
    setSubmitError('')
    try {
      const payload = buildPayload()
      const saved = isEdit
        ? await updateMutation.mutateAsync({ targetId: target.id, payload })
        : await createMutation.mutateAsync(payload)
      await onSaved?.(saved)
      onClose?.()
    } catch (err) {
      setSubmitError(getErrorMessage(err))
    }
  }

  const saving = createMutation.isPending || updateMutation.isPending
  const existingHeaders = loadedDetail?.header_keys_preview || []

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={isEdit ? `编辑被测目标 · ${loadedDetail?.name || ''}` : '新增外部 RAG 被测目标'}
      size="lg"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={saving}>
            取消
          </Button>
          <Button onClick={handleSave} loading={saving}>
            {isEdit ? '保存配置' : '创建被测目标'}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="target-name">
              名称
            </label>
            <Input
              id="target-name"
              value={name}
              onChange={setName}
              placeholder="例如：售后客服助手（预发环境）"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="target-env">
              环境标识
            </label>
            <Select
              id="target-env"
              ariaLabel="环境标识"
              options={ENV_OPTIONS}
              value={envTag}
              onChange={setEnvTag}
            />
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="target-preset">
              接入模板
            </label>
            <Select
              id="target-preset"
              ariaLabel="接入模板"
              options={presetOptions}
              value={presetType}
              onChange={handlePresetChange}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="target-method">
              请求方式
            </label>
            <Select
              id="target-method"
              ariaLabel="请求方式"
              options={METHOD_OPTIONS}
              value={httpMethod}
              onChange={setHttpMethod}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="target-format">
              响应格式
            </label>
            <Select
              id="target-format"
              ariaLabel="响应格式"
              options={FORMAT_OPTIONS}
              value={responseFormat}
              onChange={setResponseFormat}
            />
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="target-url">
            接口 URL
          </label>
          <Input
            id="target-url"
            value={endpointUrl}
            onChange={setEndpointUrl}
            placeholder="https://api.example.com/v1/chat-messages"
          />
          {activePreset?.description ? (
            <p className="mt-1 text-[11px] text-gray-500">{activePreset.description}</p>
          ) : null}
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label
              className="mb-1 block text-xs font-medium text-gray-700"
              htmlFor="target-ans-path"
            >
              Answer 提取路径（点号 / JSONPath）
            </label>
            <Input
              id="target-ans-path"
              value={answerPath}
              onChange={setAnswerPath}
              placeholder="例如：data.answer 或 choices[0].message.content"
            />
          </div>
          <div>
            <label
              className="mb-1 block text-xs font-medium text-gray-700"
              htmlFor="target-ctx-path"
            >
              引用片段路径（可选，不填则自动按黑盒评估）
            </label>
            <Input
              id="target-ctx-path"
              value={contextsPath}
              onChange={setContextsPath}
              placeholder="例如：metadata.retriever_resources"
            />
          </div>
        </div>

        {responseFormat === 'sse' ? (
          <div>
            <label
              className="mb-1 block text-xs font-medium text-gray-700"
              htmlFor="target-sse-filter"
            >
              SSE 事件过滤（可选）
            </label>
            <Input
              id="target-sse-filter"
              value={sseEventFilter}
              onChange={setSseEventFilter}
              placeholder="例如：message 或 answer"
            />
          </div>
        ) : null}

        <div>
          <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="target-tpl">
            请求体模板（支持 {'{{query}}'} 占位符）
          </label>
          <Textarea
            id="target-tpl"
            rows={4}
            value={requestTemplateText}
            onChange={setRequestTemplateText}
            className="font-mono text-xs"
          />
        </div>

        <div className="rounded border border-gray-200 bg-gray-50 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-xs font-medium text-gray-700">鉴权请求头（Headers）</p>
              <p className="text-[11px] text-gray-500">
                服务端使用 Fernet 加密存储。
                {isEdit && !headersTouched ? ' 编辑时若不新增，则保留原有加密请求头。' : ''}
              </p>
            </div>
            <Button
              size="sm"
              variant="outline"
              icon={<LuPlus className="h-3.5 w-3.5" />}
              onClick={() => {
                setHeadersTouched(true)
                setHeaderRows(prev => [...prev, { key: '', value: '' }])
              }}
            >
              添加请求头
            </Button>
          </div>
          {activePreset?.header_hints?.length ? (
            <p className="mt-1 text-[11px] text-gray-500">
              模板提示：{activePreset.header_hints.join(' · ')}
            </p>
          ) : null}
          {isEdit && existingHeaders.length > 0 && !headersTouched ? (
            <div className="mt-2 flex flex-wrap gap-2">
              {existingHeaders.map(item => (
                <Badge key={item.key} variant="default" size="sm">
                  {item.key}: {item.masked}
                </Badge>
              ))}
            </div>
          ) : null}
          {headerRows.length > 0 ? (
            <div className="mt-2 space-y-2">
              {headerRows.map((row, idx) => (
                <div key={idx} className="flex items-center gap-2">
                  <Input
                    value={row.key}
                    onChange={val => {
                      setHeadersTouched(true)
                      setHeaderRows(prev =>
                        prev.map((r, i) => (i === idx ? { ...r, key: val } : r))
                      )
                    }}
                    placeholder="Authorization"
                    aria-label={`请求头名称 ${idx + 1}`}
                  />
                  <Input
                    type="password"
                    value={row.value}
                    onChange={val => {
                      setHeadersTouched(true)
                      setHeaderRows(prev =>
                        prev.map((r, i) => (i === idx ? { ...r, value: val } : r))
                      )
                    }}
                    placeholder="Bearer sk-..."
                    aria-label={`请求头值 ${idx + 1}`}
                  />
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label="删除请求头"
                    icon={<LuTrash2 className="h-4 w-4" />}
                    onClick={() => {
                      setHeadersTouched(true)
                      setHeaderRows(prev => prev.filter((_, i) => i !== idx))
                    }}
                  />
                </div>
              ))}
            </div>
          ) : null}
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <div>
            <label
              className="mb-1 block text-xs font-medium text-gray-700"
              htmlFor="target-timeout"
            >
              超时（秒，1–180）
            </label>
            <Input
              id="target-timeout"
              type="number"
              value={timeoutSeconds}
              onChange={setTimeoutSeconds}
            />
          </div>
          <div>
            <label
              className="mb-1 block text-xs font-medium text-gray-700"
              htmlFor="target-retries"
            >
              重试次数（0–3）
            </label>
            <Input id="target-retries" type="number" value={maxRetries} onChange={setMaxRetries} />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="target-desc">
              备注说明（可选）
            </label>
            <Input
              id="target-desc"
              value={description}
              onChange={setDescription}
              placeholder="系统版本/负责团队"
            />
          </div>
        </div>

        <div className="rounded border border-gray-200 bg-white p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs font-semibold text-gray-800">连通性与黑盒/灰盒试跑探测</p>
            <Button
              size="sm"
              variant="outline"
              loading={testDraftMutation.isPending}
              icon={<LuFlaskConical className="h-3.5 w-3.5" />}
              onClick={handleTestDraft}
            >
              试跑当前配置
            </Button>
          </div>
          <div className="mt-2">
            <Input
              value={testQuery}
              onChange={setTestQuery}
              aria-label="试跑测试问题"
              placeholder="输入测试问题"
            />
          </div>
          {testResult ? (
            <div className="mt-2 rounded border border-gray-200 bg-gray-50 p-2.5 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={testResult.ok ? 'success' : 'error'} size="sm">
                  {testResult.ok ? '连通成功' : '试跑失败'}
                </Badge>
                {testResult.detected_capability ? (
                  <Badge
                    variant={targetCapabilityMeta(testResult.detected_capability).variant}
                    size="sm"
                  >
                    {targetCapabilityMeta(testResult.detected_capability).label}
                  </Badge>
                ) : null}
                <span className="font-mono text-gray-500">
                  {testResult.latency_ms} ms · HTTP {testResult.http_status ?? '—'} · 引用{' '}
                  {testResult.context_count ?? 0} 条
                </span>
              </div>
              {testResult.answer ? (
                <p className="mt-1.5 text-gray-800">答复预览：{testResult.answer}</p>
              ) : null}
              {testResult.error_message ? (
                <p className="mt-1.5 text-error-700">{testResult.error_message}</p>
              ) : null}
            </div>
          ) : null}
        </div>

        {submitError ? (
          <p role="alert" className="text-xs text-error-600">
            {submitError}
          </p>
        ) : null}
      </div>
    </Modal>
  )
}
