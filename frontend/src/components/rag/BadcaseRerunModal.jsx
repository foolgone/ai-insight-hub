import { useEffect, useMemo, useState } from 'react'
import { Button } from '../Button'
import { Input } from '../Input'
import { Modal } from '../Modal'
import { Select } from '../Select'
import { useRerunRagBadcases } from '../../hooks/useRagEvaluations'
import { getErrorMessage } from '../../lib/errorMessages'

const SCOPE_OPTIONS = [
  { label: '门禁未达标 + 人工确认失败（排除人工改判通过）', value: 'both' },
  { label: '仅门禁未达标样本（gate_failed）', value: 'gate_failed' },
  { label: '仅人工确认失败样本（review_failed）', value: 'review_failed' },
]

const RETRIEVAL_MODE_OPTIONS = [
  { label: '混合检索（hybrid）', value: 'hybrid' },
  { label: '纯向量检索（vector）', value: 'vector' },
  { label: '纯关键词检索（keyword）', value: 'keyword' },
]

const SYNTHESIS_MODE_OPTIONS = [
  { label: '原文拼接（extractive）', value: 'extractive' },
  { label: 'LLM 合成回答（llm）', value: 'llm' },
]

const PROMPT_TEMPLATE_OPTIONS = [
  { label: '严格依据参考资料（strict_grounded）', value: 'strict_grounded' },
  { label: '简明客服回复（concise_cs）', value: 'concise_cs' },
  { label: '自定义 System Prompt（custom）', value: 'custom' },
]

/**
 * Badcase 专项回归弹窗（Phase 3B）：
 * - 实时预览各筛选范围命中的 Badcase 条数；
 * - 支持调参（top_k / hybrid_alpha / score_threshold / prompt_template 等）并独立重新执行，不复用旧 Trace。
 */
export function BadcaseRerunModal({ open, onClose, run, enrichedCases = [], onCreated }) {
  const mutation = useRerunRagBadcases()
  const tuning = useMemo(() => run?.config_snapshot?.tuning || {}, [run])
  const retCfg = useMemo(() => run?.retrieval_config || {}, [run])

  const [scope, setScope] = useState('both')
  const [topK, setTopK] = useState('5')
  const [retrievalMode, setRetrievalMode] = useState('hybrid')
  const [hybridAlpha, setHybridAlpha] = useState('0.6')
  const [scoreThreshold, setScoreThreshold] = useState('0.0')
  const [synthesisMode, setSynthesisMode] = useState('extractive')
  const [temperature, setTemperature] = useState('0.1')
  const [promptTemplate, setPromptTemplate] = useState('strict_grounded')
  const [systemPrompt, setSystemPrompt] = useState('')
  const [submitError, setSubmitError] = useState('')

  useEffect(() => {
    if (!open) {
      setSubmitError('')
      return
    }
    setScope('both')
    setTopK(String(tuning.top_k ?? retCfg.top_k ?? 5))
    setRetrievalMode(String(tuning.retrieval_mode || retCfg.retrieval_mode || 'hybrid'))
    setHybridAlpha(String(tuning.hybrid_alpha ?? retCfg.hybrid_alpha ?? 0.6))
    setScoreThreshold(String(tuning.score_threshold ?? retCfg.score_threshold ?? 0.0))
    setSynthesisMode(String(tuning.synthesis_mode || retCfg.synthesis_mode || 'extractive'))
    setTemperature(String(tuning.temperature ?? retCfg.temperature ?? 0.1))
    setPromptTemplate(String(tuning.prompt_template || retCfg.prompt_template || 'strict_grounded'))
    setSystemPrompt(String(retCfg.system_prompt || ''))
  }, [open, retCfg, tuning])

  const counts = useMemo(() => {
    const gateFailed = enrichedCases.filter(c => c.gate?.isBadcase).length
    const reviewFailed = enrichedCases.filter(c => c.review?.verdict === 'fail').length
    const both = enrichedCases.filter(
      c => c.review?.verdict === 'fail' || (c.gate?.isBadcase && c.review?.verdict !== 'pass')
    ).length
    return { both, gate_failed: gateFailed, review_failed: reviewFailed }
  }, [enrichedCases])

  const selectedCount = counts[scope] ?? 0

  const handleSubmit = async e => {
    e.preventDefault()
    setSubmitError('')
    const parsedTopK = Number(topK)
    const parsedAlpha = Number(hybridAlpha)
    const parsedScore = Number(scoreThreshold)
    const parsedTemp = Number(temperature)

    if (!Number.isInteger(parsedTopK) || parsedTopK < 1 || parsedTopK > 50) {
      setSubmitError('top_k 必须是 1–50 之间的整数')
      return
    }
    if (synthesisMode === 'llm' && promptTemplate === 'custom' && !systemPrompt.trim()) {
      setSubmitError('使用 custom 模板时必须填写 System Prompt')
      return
    }

    try {
      const created = await mutation.mutateAsync({
        runId: run.id,
        payload: {
          scope,
          top_k: parsedTopK,
          retrieval_mode: retrievalMode,
          hybrid_alpha: Number.isFinite(parsedAlpha) ? parsedAlpha : 0.6,
          score_threshold: Number.isFinite(parsedScore) ? parsedScore : 0.0,
          synthesis_mode: synthesisMode,
          temperature: Number.isFinite(parsedTemp) ? parsedTemp : 0.1,
          prompt_template: promptTemplate,
          ...(promptTemplate === 'custom' ? { system_prompt: systemPrompt.trim() } : {}),
        },
      })
      onCreated?.(created)
    } catch (err) {
      setSubmitError(getErrorMessage(err))
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Badcase 专项回归（调参复测）" size="lg">
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="rounded border border-gray-200 bg-gray-50 px-3 py-2 text-xs text-gray-600">
          仅重跑当前命中的 Badcase 样本，新参数会全量重新执行检索与生成（不复用原 Run 的旧
          Trace），显著降低迭代验证成本。
        </div>

        {submitError ? (
          <p
            role="alert"
            className="rounded border border-error-200 bg-error-50 p-2.5 text-xs text-error-700"
          >
            {submitError}
          </p>
        ) : null}

        <div>
          <label className="mb-1 block text-xs font-medium text-gray-700">
            Badcase 筛选范围（当前已加载命中 {selectedCount} 条）
          </label>
          <Select
            ariaLabel="选择 Badcase 筛选范围"
            options={SCOPE_OPTIONS}
            value={scope}
            onChange={val => setScope(val)}
          />
          <p className="mt-1 text-[11px] text-gray-500">
            统计参考：综合 Badcase {counts.both} 条 · 门禁未达标 {counts.gate_failed} 条 ·
            人工确认失败 {counts.review_failed} 条
          </p>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700">召回数量 top_k</label>
            <Input
              type="number"
              min={1}
              max={50}
              aria-label="top_k"
              value={topK}
              onChange={setTopK}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700">检索策略</label>
            <Select
              ariaLabel="选择检索策略"
              options={RETRIEVAL_MODE_OPTIONS}
              value={retrievalMode}
              onChange={val => setRetrievalMode(val)}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700">
              混合权重 hybrid_alpha（0–1）
            </label>
            <Input
              type="number"
              step="0.05"
              min={0}
              max={1}
              aria-label="hybrid_alpha"
              value={hybridAlpha}
              onChange={setHybridAlpha}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700">
              相似度阈值 score_threshold
            </label>
            <Input
              type="number"
              step="0.05"
              min={0}
              max={1}
              aria-label="score_threshold"
              value={scoreThreshold}
              onChange={setScoreThreshold}
            />
          </div>
        </div>

        {run?.execution_mode !== 'retrieve' ? (
          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-gray-700">回答生成策略</label>
              <Select
                ariaLabel="选择生成策略"
                options={SYNTHESIS_MODE_OPTIONS}
                value={synthesisMode}
                onChange={val => setSynthesisMode(val)}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-gray-700">Prompt 模板</label>
              <Select
                ariaLabel="选择 Prompt 模板"
                options={PROMPT_TEMPLATE_OPTIONS}
                value={promptTemplate}
                onChange={val => setPromptTemplate(val)}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-gray-700">
                温度 temperature
              </label>
              <Input
                type="number"
                step="0.05"
                min={0}
                max={1}
                aria-label="temperature"
                value={temperature}
                onChange={setTemperature}
              />
            </div>
          </div>
        ) : null}

        {run?.execution_mode !== 'retrieve' && promptTemplate === 'custom' ? (
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700">
              自定义 System Prompt *
            </label>
            <textarea
              rows={3}
              value={systemPrompt}
              onChange={e => setSystemPrompt(e.target.value)}
              className="w-full rounded border border-gray-300 px-3 py-2 text-sm text-gray-900 focus:border-primary-500 focus:outline-none"
              placeholder="输入自定义系统提示词"
            />
          </div>
        ) : null}

        <div className="flex items-center justify-end gap-2 border-t border-gray-100 pt-3">
          <Button type="button" variant="outline" onClick={onClose}>
            取消
          </Button>
          <Button type="submit" disabled={mutation.isPending || selectedCount === 0}>
            {mutation.isPending ? '提交中...' : `发起专项回归（${selectedCount} 条）`}
          </Button>
        </div>
      </form>
    </Modal>
  )
}
