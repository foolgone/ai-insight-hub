import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { LuChevronDown } from 'react-icons/lu'
import { Button } from '../Button'
import { Checkbox } from '../Checkbox'
import { Input } from '../Input'
import { Modal } from '../Modal'
import { Select } from '../Select'
import { Switch } from '../Switch'
import { getErrorMessage } from '../../lib/errorMessages'
import { useDataSourcesQuery } from '../../hooks/useDataSources'
import {
  useCreateRagEvaluation,
  useDatasetVersionPreflightQuery,
  useDatasetVersionsQuery,
  useDatasetsQuery,
} from '../../hooks/useRagEvaluations'
import { useRagTargetsQuery } from '../../hooks/useRagTargets'
import { EVIDENCE_MATCH_MODE_OPTIONS, targetCapabilityMeta } from '../../lib/ragEvaluation'

const MODE_OPTIONS = [
  { label: 'query：执行检索 + 生成答案 + Judge', value: 'query' },
  { label: 'retrieve：只执行检索（0 LLM 费用）', value: 'retrieve' },
]

const ADAPTER_OPTIONS = [
  { label: '平台知识库（pgvector 混合检索）', value: 'knowledge_base' },
  { label: '第三方外部 HTTP 系统（http_target）', value: 'http_target' },
  { label: 'mock（本地模拟，验证链路）', value: 'mock' },
  { label: 'weknora（外部知识库）', value: 'weknora' },
]

const SPLIT_OPTIONS = [
  { label: '测试集（test）', value: 'test' },
  { label: '验证集（valid）', value: 'valid' },
  { label: '训练集（train）', value: 'train' },
]

const RETRIEVAL_MODE_OPTIONS = [
  { label: '混合检索（向量 + 关键词）', value: 'hybrid' },
  { label: '纯向量检索（语义优先）', value: 'vector' },
  { label: '纯关键词检索（pg_trgm）', value: 'keyword' },
]

const PRECISION_MODE_OPTIONS = [
  { label: 'Precision@K（命中比例）', value: 'at_k' },
  { label: 'AP@K（兼顾排序位置）', value: 'ap' },
]

const SYNTHESIS_MODE_OPTIONS = [
  { label: 'FAQ 原文拼接（0 Token，保底忠实）', value: 'extractive' },
  { label: 'LLM 基于检索上下文生成回答', value: 'llm' },
]

const PROMPT_TEMPLATE_OPTIONS = [
  { label: '严格依据参考资料（无证据拒答）', value: 'strict_grounded' },
  { label: '简明专业客服回复风格', value: 'concise_cs' },
  { label: '自定义 System Prompt', value: 'custom' },
]

const JUDGE_METRIC_OPTIONS = [
  {
    key: 'faithfulness',
    label: 'Faithfulness（忠实度 · F）',
    description: '防幻觉：回答中的事实陈述是否完全有检索引用片段支撑（黑盒模式自动跳过）',
  },
  {
    key: 'answer_correctness',
    label: 'Answer Correctness（答案正确性 · C）',
    description: '对标参考答案：事实是否准确、关键要点是否遗漏',
  },
  {
    key: 'answer_relevancy',
    label: 'Answer Relevancy（答案相关性 · R）',
    description: '是否切题：直接回应用户问题、识别答非所问与套话',
  },
]

/**
 * 新建 RAG 评测 Run（Phase 1 全链路参数可调）。
 * 暴露：数据集/版本前置体检/split/分类、模式（支持端到端联合评估）、检索权重与阈值、生成参数。
 */
export function CreateRagEvaluationModal({
  open,
  onClose,
  onCreated,
  initialDatasetId = '',
  initialVersionId = '',
}) {
  const [datasetId, setDatasetId] = useState(initialDatasetId || '')
  const [versionId, setVersionId] = useState(initialVersionId || '')
  const [split, setSplit] = useState('test')
  const [category, setCategory] = useState('')
  const [mode, setMode] = useState('query')
  const [includeRetrievalMetrics, setIncludeRetrievalMetrics] = useState(true)
  const [adapter, setAdapter] = useState('knowledge_base')
  const [datasourceId, setDatasourceId] = useState('')
  const [targetId, setTargetId] = useState('')
  const [limit, setLimit] = useState('20')
  const [topK, setTopK] = useState('5')
  const [retrievalMode, setRetrievalMode] = useState('hybrid')
  const [hybridAlpha, setHybridAlpha] = useState('0.6')
  const [scoreThreshold, setScoreThreshold] = useState('0.0')
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [synthesisMode, setSynthesisMode] = useState('extractive')
  const [temperature, setTemperature] = useState('0.1')
  const [promptTemplate, setPromptTemplate] = useState('strict_grounded')
  const [systemPrompt, setSystemPrompt] = useState('')
  const [precisionMode, setPrecisionMode] = useState('at_k')
  const [evidenceMatchMode, setEvidenceMatchMode] = useState('exact')
  const [selectedJudgeMetrics, setSelectedJudgeMetrics] = useState([
    'faithfulness',
    'answer_correctness',
    'answer_relevancy',
  ])
  const [useJudgeCache, setUseJudgeCache] = useState(true)
  const [faithfulnessThreshold, setFaithfulnessThreshold] = useState('0.85')
  const [correctnessThreshold, setCorrectnessThreshold] = useState('0.80')
  const [hitRateThreshold, setHitRateThreshold] = useState('0.85')
  const [submitError, setSubmitError] = useState('')
  const previousDatasetRef = useRef(initialDatasetId || '')

  const datasetsQuery = useDatasetsQuery(open)
  const versionsQuery = useDatasetVersionsQuery(datasetId)
  const preflightQuery = useDatasetVersionPreflightQuery(datasetId, versionId, {
    enabled: open && Boolean(datasetId && versionId),
  })
  const datasourcesQuery = useDataSourcesQuery(
    { page: 1, limit: 100, sort: '-created_at' },
    { enabled: open && adapter === 'knowledge_base' }
  )
  const targetsQuery = useRagTargetsQuery(
    { page: 1, limit: 100 },
    { enabled: open && adapter === 'http_target' }
  )
  const createMutation = useCreateRagEvaluation()

  useEffect(() => {
    if (open) return
    previousDatasetRef.current = ''
    setDatasetId('')
    setVersionId('')
    setSplit('test')
    setCategory('')
    setMode('query')
    setIncludeRetrievalMetrics(true)
    setAdapter('knowledge_base')
    setDatasourceId('')
    setTargetId('')
    setLimit('20')
    setTopK('5')
    setRetrievalMode('hybrid')
    setHybridAlpha('0.6')
    setScoreThreshold('0.0')
    setShowAdvanced(false)
    setSynthesisMode('extractive')
    setTemperature('0.1')
    setPromptTemplate('strict_grounded')
    setSystemPrompt('')
    setPrecisionMode('at_k')
    setEvidenceMatchMode('exact')
    setSelectedJudgeMetrics(['faithfulness', 'answer_correctness', 'answer_relevancy'])
    setUseJudgeCache(true)
    setFaithfulnessThreshold('0.85')
    setCorrectnessThreshold('0.80')
    setHitRateThreshold('0.85')
    setSubmitError('')
  }, [open])

  useEffect(() => {
    if (!open) return
    if (previousDatasetRef.current === datasetId) return
    previousDatasetRef.current = datasetId
    setVersionId('')
    setCategory('')
  }, [datasetId, open])

  const datasetOptions = useMemo(
    () =>
      (datasetsQuery.data?.items || []).map(item => ({
        label: item.name,
        value: item.id,
      })),
    [datasetsQuery.data]
  )

  const versionOptions = useMemo(() => {
    const rows = Array.isArray(versionsQuery.data)
      ? versionsQuery.data
      : versionsQuery.data?.items || []
    return rows.map(item => ({
      label: `v${item.version} · ${item.status} · ${item.item_count} 条`,
      value: item.id,
    }))
  }, [versionsQuery.data])

  const datasourceOptions = useMemo(
    () => [
      { label: '自动选择含知识库的最近数据源', value: '' },
      ...(datasourcesQuery.data?.items || []).map(item => ({
        label: item.name,
        value: item.id,
      })),
    ],
    [datasourcesQuery.data]
  )

  const targetsList = useMemo(() => targetsQuery.data?.items || [], [targetsQuery.data])
  const targetOptions = useMemo(
    () =>
      targetsList.map(item => ({
        label: `${item.name} · ${item.env_tag} · ${targetCapabilityMeta(item.detected_capability).label}`,
        value: item.id,
      })),
    [targetsList]
  )
  const selectedTarget = useMemo(
    () => targetsList.find(item => item.id === targetId) || null,
    [targetsList, targetId]
  )

  const preflight = preflightQuery.data || null
  const categoryOptions = useMemo(() => {
    const cats = Array.isArray(preflight?.categories) ? preflight.categories : []
    return [{ label: '全部分类', value: '' }, ...cats.map(cat => ({ label: cat, value: cat }))]
  }, [preflight])

  const splitTotal = preflight?.by_split?.[split] ?? null
  const splitWithAnswer = preflight?.with_gold_answer?.[split] ?? null
  const splitWithEvidence = preflight?.with_gold_evidence?.[split] ?? null

  const toggleJudgeMetric = metricKey => {
    setSelectedJudgeMetrics(prev =>
      prev.includes(metricKey) ? prev.filter(item => item !== metricKey) : [...prev, metricKey]
    )
  }

  const handleSubmit = async () => {
    setSubmitError('')
    if (!versionId) {
      setSubmitError('请选择数据集版本')
      return
    }
    const parsedLimit = Number(limit)
    if (!Number.isFinite(parsedLimit) || parsedLimit < 1 || parsedLimit > 200) {
      setSubmitError('条数上限需在 1–200 之间')
      return
    }
    const parsedTopK = Number(topK)
    if (!Number.isFinite(parsedTopK) || parsedTopK < 1 || parsedTopK > 50) {
      setSubmitError('top_k 需在 1–50 之间')
      return
    }
    const parsedAlpha = Number(hybridAlpha)
    if (!Number.isFinite(parsedAlpha) || parsedAlpha < 0 || parsedAlpha > 1) {
      setSubmitError('向量权重需在 0.0–1.0 之间')
      return
    }
    const parsedThreshold = Number(scoreThreshold)
    if (!Number.isFinite(parsedThreshold) || parsedThreshold < 0 || parsedThreshold > 1) {
      setSubmitError('相似度阈值需在 0.0–1.0 之间')
      return
    }
    const parsedTemp = Number(temperature)
    if (!Number.isFinite(parsedTemp) || parsedTemp < 0 || parsedTemp > 1) {
      setSubmitError('生成温度需在 0.0–1.0 之间')
      return
    }
    const parsedFaithfulnessThreshold = Number(faithfulnessThreshold)
    const parsedCorrectnessThreshold = Number(correctnessThreshold)
    const parsedHitRateThreshold = Number(hitRateThreshold)
    if (
      !Number.isFinite(parsedFaithfulnessThreshold) ||
      parsedFaithfulnessThreshold < 0 ||
      parsedFaithfulnessThreshold > 1 ||
      !Number.isFinite(parsedCorrectnessThreshold) ||
      parsedCorrectnessThreshold < 0 ||
      parsedCorrectnessThreshold > 1 ||
      !Number.isFinite(parsedHitRateThreshold) ||
      parsedHitRateThreshold < 0 ||
      parsedHitRateThreshold > 1
    ) {
      setSubmitError('验收门禁阈值需在 0.0–1.0 之间')
      return
    }
    if (adapter === 'http_target' && !targetId) {
      setSubmitError('请选择已配置的第三方 RAG 被测目标')
      return
    }
    if (mode === 'query' && selectedJudgeMetrics.length === 0) {
      setSubmitError('query 模式至少选择一个 Judge 指标')
      return
    }
    if (
      mode === 'query' &&
      adapter === 'knowledge_base' &&
      synthesisMode === 'llm' &&
      promptTemplate === 'custom' &&
      !systemPrompt.trim()
    ) {
      setSubmitError('自定义模板请填写 System Prompt')
      return
    }

    try {
      const created = await createMutation.mutateAsync({
        dataset_version_id: versionId,
        execution_mode: mode,
        adapter,
        ...(adapter === 'http_target' && targetId ? { target_id: targetId } : {}),
        ...(adapter === 'knowledge_base' && datasourceId ? { datasource_id: datasourceId } : {}),
        split,
        ...(category ? { category } : {}),
        limit: Math.trunc(parsedLimit),
        top_k: Math.trunc(parsedTopK),
        precision_mode: precisionMode,
        ...(mode === 'retrieve' || includeRetrievalMetrics
          ? { evidence_match_mode: evidenceMatchMode }
          : {}),
        ...(adapter === 'knowledge_base'
          ? {
              retrieval_mode: retrievalMode,
              hybrid_alpha: parsedAlpha,
              score_threshold: parsedThreshold,
              ...(mode === 'query'
                ? {
                    synthesis_mode: synthesisMode,
                    temperature: parsedTemp,
                    prompt_template: promptTemplate,
                    ...(promptTemplate === 'custom' ? { system_prompt: systemPrompt.trim() } : {}),
                  }
                : {}),
            }
          : {}),
        ...(mode === 'query'
          ? {
              include_retrieval_metrics: includeRetrievalMetrics,
              judge_metrics: selectedJudgeMetrics,
              use_judge_cache: useJudgeCache,
            }
          : {}),
        thresholds: {
          faithfulness: parsedFaithfulnessThreshold,
          answer_correctness: parsedCorrectnessThreshold,
          hit_rate: parsedHitRateThreshold,
        },
      })
      onCreated?.(created)
      onClose?.()
    } catch (error) {
      if ((error?.status ?? error?.response?.status) === 428) {
        onClose()
        return
      }
      setSubmitError(getErrorMessage(error))
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="新建 RAG 评测"
      size="lg"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            取消
          </Button>
          <Button onClick={handleSubmit} loading={createMutation.isPending} disabled={!versionId}>
            创建并运行
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="rag-dataset">
              数据集
            </label>
            <Select
              options={datasetOptions}
              value={datasetId}
              onChange={setDatasetId}
              placeholder={datasetsQuery.isLoading ? '加载数据集中…' : '选择数据集'}
              searchable
              disabled={datasetsQuery.isLoading}
              ariaLabel="数据集"
            />
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="rag-version">
              数据集版本
            </label>
            <Select
              options={versionOptions}
              value={versionId}
              onChange={setVersionId}
              placeholder={
                !datasetId ? '先选择数据集' : versionsQuery.isLoading ? '加载版本中…' : '选择版本'
              }
              disabled={!datasetId || versionsQuery.isLoading}
              ariaLabel="数据集版本"
            />
          </div>
        </div>

        {!datasetsQuery.isLoading && !datasetOptions.length ? (
          <p className="text-xs text-gray-500">
            还没有已发布的数据集版本。先到{' '}
            <Link className="text-primary-700 underline" to="/qa-datasets">
              QA 数据集
            </Link>{' '}
            创建、导入并发布版本，再回来创建评测。
          </p>
        ) : null}

        {preflight ? (
          <div className="rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-xs text-gray-600">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>
                前置体检（{split} 切片）：共{' '}
                <strong className="font-mono text-gray-900">{splitTotal}</strong> 条 · 含参考答案{' '}
                <strong className="font-mono text-gray-900">{splitWithAnswer}</strong> 条 ·
                含参考证据 <strong className="font-mono text-gray-900">{splitWithEvidence}</strong>{' '}
                条
              </span>
            </div>
            {splitTotal === 0 ? (
              <p className="mt-1 text-warning-700">
                当前 {split} 切片暂无数据，请切换其他切片或先导入条目。
              </p>
            ) : splitWithEvidence === 0 ? (
              <p className="mt-1 text-warning-700">
                当前切片暂无参考证据（gold_evidence），Hit Rate / MRR 等检索指标将标记为
                skipped（不影响 Judge 评分）。
              </p>
            ) : null}
          </div>
        ) : null}

        <div className="grid gap-4 sm:grid-cols-3">
          <div>
            <span className="mb-1 block text-xs font-medium text-gray-700">数据切片（split）</span>
            <Select
              options={SPLIT_OPTIONS}
              value={split}
              onChange={setSplit}
              ariaLabel="数据切片"
            />
          </div>
          {categoryOptions.length > 1 ? (
            <div>
              <span className="mb-1 block text-xs font-medium text-gray-700">业务分类（可选）</span>
              <Select
                options={categoryOptions}
                value={category}
                onChange={setCategory}
                ariaLabel="业务分类"
              />
            </div>
          ) : null}
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="rag-limit">
              条数上限（1–200）
            </label>
            <Input
              id="rag-limit"
              type="number"
              value={limit}
              onChange={setLimit}
              placeholder="20"
            />
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="rag-mode">
              执行模式
            </label>
            <Select options={MODE_OPTIONS} value={mode} onChange={setMode} ariaLabel="执行模式" />
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="rag-adapter">
              RAG 适配器
            </label>
            <Select
              options={ADAPTER_OPTIONS}
              value={adapter}
              onChange={setAdapter}
              ariaLabel="RAG 适配器"
            />
          </div>
        </div>

        {mode === 'query' ? (
          <Switch
            label="同时计算检索指标（Hit Rate / MRR / Recall，0 额外 Token 成本）"
            checked={includeRetrievalMetrics}
            onCheckedChange={setIncludeRetrievalMetrics}
          />
        ) : null}

        {adapter === 'http_target' ? (
          <div className="space-y-2 rounded-lg border border-gray-200 bg-gray-50/70 p-3.5">
            <label className="block text-xs font-medium text-gray-700" htmlFor="rag-http-target">
              第三方外部被测系统
            </label>
            <Select
              id="rag-http-target"
              ariaLabel="第三方外部被测系统"
              options={targetOptions}
              value={targetId}
              onChange={setTargetId}
              placeholder={
                targetsQuery.isLoading
                  ? '加载被测目标中…'
                  : targetOptions.length === 0
                    ? '暂无已配置目标，请先到「被测外部系统」标签新增'
                    : '选择外部被测目标'
              }
              disabled={targetsQuery.isLoading}
            />
            {selectedTarget?.detected_capability === 'blackbox' ? (
              <p className="text-[11px] text-warning-700">
                当前目标定性为「黑盒（仅答复）」：运行时将诚实跳过检索层与 Faithfulness 指标，不伪造
                0 分。
              </p>
            ) : null}
            {mode === 'retrieve' || includeRetrievalMetrics ? (
              <div className="pt-1">
                <label
                  className="mb-1 block text-xs font-medium text-gray-700"
                  htmlFor="rag-http-evidence-match"
                >
                  证据匹配模式
                </label>
                <Select
                  id="rag-http-evidence-match"
                  ariaLabel="证据匹配模式"
                  options={EVIDENCE_MATCH_MODE_OPTIONS}
                  value={evidenceMatchMode}
                  onChange={setEvidenceMatchMode}
                />
                <p className="mt-1 text-[11px] text-gray-500">
                  外部灰盒返回片段含噪声或无 chunk_id 时，推荐选「宽松子串匹配（substring）」
                </p>
              </div>
            ) : null}
          </div>
        ) : null}

        {adapter === 'knowledge_base' ? (
          <div className="space-y-3 rounded-lg border border-gray-200 p-3.5">
            <div>
              <label
                className="mb-1 block text-xs font-medium text-gray-700"
                htmlFor="rag-datasource"
              >
                目标知识库数据源（可选）
              </label>
              <Select
                options={datasourceOptions}
                value={datasourceId}
                onChange={setDatasourceId}
                disabled={datasourcesQuery.isLoading}
                ariaLabel="目标知识库数据源"
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-gray-700" htmlFor="rag-top-k">
                  top_k（1–50）
                </label>
                <Input
                  id="rag-top-k"
                  type="number"
                  value={topK}
                  onChange={setTopK}
                  placeholder="5"
                />
              </div>
              <div>
                <span className="mb-1 block text-xs font-medium text-gray-700">检索方式</span>
                <Select
                  options={RETRIEVAL_MODE_OPTIONS}
                  value={retrievalMode}
                  onChange={setRetrievalMode}
                  ariaLabel="检索方式"
                />
              </div>
              {retrievalMode === 'hybrid' ? (
                <div>
                  <label
                    className="mb-1 block text-xs font-medium text-gray-700"
                    htmlFor="rag-alpha"
                  >
                    向量权重（0–1）
                  </label>
                  <Input
                    id="rag-alpha"
                    type="number"
                    value={hybridAlpha}
                    onChange={setHybridAlpha}
                    placeholder="0.6"
                  />
                </div>
              ) : null}
              <div>
                <label
                  className="mb-1 block text-xs font-medium text-gray-700"
                  htmlFor="rag-threshold"
                >
                  相似度阈值（0–1）
                </label>
                <Input
                  id="rag-threshold"
                  type="number"
                  value={scoreThreshold}
                  onChange={setScoreThreshold}
                  placeholder="0.0"
                />
              </div>
            </div>
          </div>
        ) : (
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="rag-top-k">
              top_k（1–50）
            </label>
            <Input id="rag-top-k" type="number" value={topK} onChange={setTopK} placeholder="5" />
          </div>
        )}

        <div className="rounded-lg border border-gray-200 bg-gray-50/60">
          <button
            type="button"
            onClick={() => setShowAdvanced(prev => !prev)}
            className="flex w-full items-center justify-between px-3.5 py-2.5 text-left text-xs font-medium text-gray-700 hover:text-gray-900"
          >
            <span>生成与高级评测设置</span>
            <LuChevronDown
              className={`h-4 w-4 text-gray-400 transition-transform ${
                showAdvanced ? 'rotate-180' : ''
              }`}
            />
          </button>
          {showAdvanced ? (
            <div className="space-y-3 border-t border-gray-200 px-3.5 py-3">
              {mode === 'query' && adapter === 'knowledge_base' ? (
                <div className="grid gap-3 sm:grid-cols-3">
                  <div>
                    <span className="mb-1 block text-xs font-medium text-gray-700">
                      回答生成模式
                    </span>
                    <Select
                      options={SYNTHESIS_MODE_OPTIONS}
                      value={synthesisMode}
                      onChange={setSynthesisMode}
                      ariaLabel="回答生成模式"
                    />
                  </div>
                  {synthesisMode === 'llm' ? (
                    <>
                      <div>
                        <label
                          className="mb-1 block text-xs font-medium text-gray-700"
                          htmlFor="rag-temperature"
                        >
                          生成温度（0–1）
                        </label>
                        <Input
                          id="rag-temperature"
                          type="number"
                          value={temperature}
                          onChange={setTemperature}
                          placeholder="0.1"
                        />
                      </div>
                      <div>
                        <span className="mb-1 block text-xs font-medium text-gray-700">
                          回答 Prompt 模板
                        </span>
                        <Select
                          options={PROMPT_TEMPLATE_OPTIONS}
                          value={promptTemplate}
                          onChange={setPromptTemplate}
                          ariaLabel="回答 Prompt 模板"
                        />
                      </div>
                    </>
                  ) : null}
                </div>
              ) : null}

              {mode === 'query' &&
              adapter === 'knowledge_base' &&
              synthesisMode === 'llm' &&
              promptTemplate === 'custom' ? (
                <div>
                  <label
                    className="mb-1 block text-xs font-medium text-gray-700"
                    htmlFor="rag-system-prompt"
                  >
                    自定义 System Prompt
                  </label>
                  <textarea
                    id="rag-system-prompt"
                    rows={3}
                    value={systemPrompt}
                    onChange={event => setSystemPrompt(event.target.value)}
                    placeholder="输入严格基于参考资料的问答提示词..."
                    className="w-full rounded border border-gray-300 bg-white px-2.5 py-2 text-xs text-gray-800 focus:border-primary-500 focus:outline-none focus:ring-2 focus:ring-primary-500/20"
                  />
                </div>
              ) : null}

              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <span className="mb-1 block text-xs font-medium text-gray-700">
                    Context Precision 口径
                  </span>
                  <Select
                    options={PRECISION_MODE_OPTIONS}
                    value={precisionMode}
                    onChange={setPrecisionMode}
                    ariaLabel="Precision口径"
                  />
                </div>
                {adapter !== 'http_target' && (mode === 'retrieve' || includeRetrievalMetrics) ? (
                  <div>
                    <span className="mb-1 block text-xs font-medium text-gray-700">
                      证据匹配模式
                    </span>
                    <Select
                      options={EVIDENCE_MATCH_MODE_OPTIONS}
                      value={evidenceMatchMode}
                      onChange={setEvidenceMatchMode}
                      ariaLabel="证据匹配模式"
                    />
                  </div>
                ) : null}
                {mode === 'query' ? (
                  <div>
                    <span className="mb-1.5 block text-xs font-medium text-gray-700">
                      Judge 生成指标
                    </span>
                    <div className="space-y-2">
                      {JUDGE_METRIC_OPTIONS.map(item => (
                        <div key={item.key}>
                          <Checkbox
                            label={item.label}
                            checked={selectedJudgeMetrics.includes(item.key)}
                            onCheckedChange={() => toggleJudgeMetric(item.key)}
                          />
                          <p className="ml-6 mt-0.5 text-[11px] text-gray-500">
                            {item.description}
                          </p>
                        </div>
                      ))}
                    </div>
                    <div className="mt-3 rounded-md border border-gray-200 bg-gray-50 px-3 py-2.5">
                      <Switch
                        checked={useJudgeCache}
                        onCheckedChange={setUseJudgeCache}
                        label="复用 Judge 评测缓存"
                      />
                      <p className="mt-1 text-[11px] text-gray-500">
                        相同问题、回答、上下文与 Judge 模型/Prompt 配置直接复用 7 天内有效评分（0
                        额外费用）；做稳定性方差测试时可关闭。
                      </p>
                    </div>
                  </div>
                ) : null}
              </div>

              <div className="border-t border-gray-200 pt-3">
                <span className="mb-1.5 block text-xs font-medium text-gray-700">
                  验收门禁阈值（0.0–1.0，低于阈值记为 Badcase）
                </span>
                <div className="grid gap-3 sm:grid-cols-3">
                  <div>
                    <label
                      className="mb-1 block text-[11px] text-gray-600"
                      htmlFor="rag-threshold-faithfulness"
                    >
                      忠实度 (Faithfulness) 阈值
                    </label>
                    <Input
                      id="rag-threshold-faithfulness"
                      type="number"
                      step="0.05"
                      value={faithfulnessThreshold}
                      onChange={setFaithfulnessThreshold}
                      placeholder="0.85"
                    />
                  </div>
                  <div>
                    <label
                      className="mb-1 block text-[11px] text-gray-600"
                      htmlFor="rag-threshold-correctness"
                    >
                      正确性 (Correctness) 阈值
                    </label>
                    <Input
                      id="rag-threshold-correctness"
                      type="number"
                      step="0.05"
                      value={correctnessThreshold}
                      onChange={setCorrectnessThreshold}
                      placeholder="0.80"
                    />
                  </div>
                  <div>
                    <label
                      className="mb-1 block text-[11px] text-gray-600"
                      htmlFor="rag-threshold-hit-rate"
                    >
                      命中率 (Hit Rate) 阈值
                    </label>
                    <Input
                      id="rag-threshold-hit-rate"
                      type="number"
                      step="0.05"
                      value={hitRateThreshold}
                      onChange={setHitRateThreshold}
                      placeholder="0.85"
                    />
                  </div>
                </div>
              </div>
            </div>
          ) : null}
        </div>

        {submitError ? (
          <p role="alert" className="text-sm text-error-700">
            {submitError}
          </p>
        ) : null}
      </div>
    </Modal>
  )
}
