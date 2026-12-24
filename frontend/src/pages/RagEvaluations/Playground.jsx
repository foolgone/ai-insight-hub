import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  LuArrowLeft,
  LuBookOpen,
  LuChevronDown,
  LuExternalLink,
  LuInfo,
  LuPlay,
} from 'react-icons/lu'
import { Badge } from '../../components/Badge'
import { PageHeader } from '../../components/common/PageHeader'
import { Button } from '../../components/Button'
import { Checkbox } from '../../components/Checkbox'
import { Empty } from '../../components/Empty'
import { Input } from '../../components/Input'
import { Select } from '../../components/Select'
import { Switch } from '../../components/Switch'
import { EpistemicBoundaryBanner } from '../../components/rag/EpistemicBoundaryBanner'
import { MetricGuideDrawer } from '../../components/rag/MetricGuideDrawer'
import { MetricTooltip } from '../../components/rag/MetricHint'
import { useDataSourcesQuery } from '../../hooks/useDataSources'
import {
  useDatasetItemQuery,
  useRagEvaluationQuery,
  useRagEvaluationResultsQuery,
  useRunRagPlayground,
} from '../../hooks/useRagEvaluations'
import { useRagTargetsQuery } from '../../hooks/useRagTargets'
import { getErrorMessage } from '../../lib/errorMessages'
import {
  EVIDENCE_MATCH_MODE_OPTIONS,
  EXPECTED_BEHAVIOR_OPTIONS,
  formatScore,
  metricLayerMeta,
  metricMeta,
  resultStatusMeta,
  rootCauseLabel,
  shortId,
  symptomTagLabel,
  targetCapabilityMeta,
} from '../../lib/ragEvaluation'

const MODE_OPTIONS = [
  { label: 'query：执行检索 + 生成答案 + 评分', value: 'query' },
  { label: 'retrieve：只执行检索（0 LLM 费用）', value: 'retrieve' },
]

const ADAPTER_OPTIONS = [
  { label: '平台知识库（pgvector 混合检索）', value: 'knowledge_base' },
  { label: '第三方外部 HTTP 系统（http_target）', value: 'http_target' },
  { label: 'weknora（环境变量目标）', value: 'weknora' },
  { label: 'mock（本地模拟）', value: 'mock' },
]

const RETRIEVAL_MODE_OPTIONS = [
  { label: '混合检索（向量 + 关键词）', value: 'hybrid' },
  { label: '纯向量检索（语义优先）', value: 'vector' },
  { label: '纯关键词检索（pg_trgm）', value: 'keyword' },
]

const SYNTHESIS_MODE_OPTIONS = [
  { label: 'FAQ 原文拼接（0 Token）', value: 'extractive' },
  { label: 'LLM 基于上下文生成', value: 'llm' },
]

const PROMPT_TEMPLATE_OPTIONS = [
  { label: '严格依据参考资料（拒答优先）', value: 'strict_grounded' },
  { label: '简明专业客服回复风格', value: 'concise_cs' },
  { label: '自定义 System Prompt', value: 'custom' },
]

const JUDGE_METRIC_OPTIONS = [
  { key: 'faithfulness', label: 'Faithfulness（忠实度 · F）' },
  { key: 'answer_correctness', label: 'Answer Correctness（答案正确性 · C）' },
  { key: 'answer_relevancy', label: 'Answer Relevancy（答案相关性 · R）' },
]

const SAMPLE_QUERIES = [
  '7天无理由退货运费谁承担？',
  '订单签收后电子发票多久开具？',
  '商品收到破损怎么申请换货或赔付？',
]

function splitCommaTerms(text) {
  return String(text || '')
    .split(/[,，\n]/)
    .map(item => item.trim())
    .filter(Boolean)
}

function deltaText(baseScore, currentScore) {
  if (
    typeof baseScore !== 'number' ||
    !Number.isFinite(baseScore) ||
    typeof currentScore !== 'number' ||
    !Number.isFinite(currentScore)
  ) {
    return null
  }
  const diff = currentScore - baseScore
  const sign = diff > 0 ? '+' : ''
  return { diff, text: `${sign}${diff.toFixed(3)}` }
}

/**
 * 单题 Playground 即时重跑与调试工作台：
 * 支持自由出题测试，也支持从任意 Badcase 通过 `?run_id=...&item_id=...` 一键带入参数与基线对照。
 */
export default function RagEvaluationPlayground() {
  const [searchParams] = useSearchParams()
  const sourceRunId = searchParams.get('run_id') || ''
  const sourceItemId = searchParams.get('item_id') || ''

  const [query, setQuery] = useState('')
  const [goldAnswer, setGoldAnswer] = useState('')
  const [expectedBehavior, setExpectedBehavior] = useState('answer')
  const [goldEvidenceText, setGoldEvidenceText] = useState('')
  const [mustContainText, setMustContainText] = useState('')
  const [mustNotContainText, setMustNotContainText] = useState('')
  const [showGoldExtras, setShowGoldExtras] = useState(false)

  const [adapter, setAdapter] = useState('knowledge_base')
  const [targetId, setTargetId] = useState('')
  const [datasourceId, setDatasourceId] = useState('')
  const [executionMode, setExecutionMode] = useState('query')
  const [topK, setTopK] = useState('5')
  const [retrievalMode, setRetrievalMode] = useState('hybrid')
  const [hybridAlpha, setHybridAlpha] = useState('0.6')
  const [scoreThreshold, setScoreThreshold] = useState('0.0')
  const [synthesisMode, setSynthesisMode] = useState('extractive')
  const [temperature, setTemperature] = useState('0.1')
  const [promptTemplate, setPromptTemplate] = useState('strict_grounded')
  const [systemPrompt, setSystemPrompt] = useState('')
  const [evidenceMatchMode, setEvidenceMatchMode] = useState('exact')
  const [includeRetrievalMetrics, setIncludeRetrievalMetrics] = useState(true)
  const [runJudge, setRunJudge] = useState(true)
  const [judgeMetrics, setJudgeMetrics] = useState([
    'faithfulness',
    'answer_correctness',
    'answer_relevancy',
  ])

  const [submitError, setSubmitError] = useState('')
  const [guideOpen, setGuideOpen] = useState(false)
  const [history, setHistory] = useState([])
  const [selectedHistoryIdx, setSelectedHistoryIdx] = useState(0)

  const hydratedRunRef = useRef('')
  const hydratedItemRef = useRef('')

  const runQuery = useRagEvaluationQuery(sourceRunId)
  const sourceRun = runQuery.data
  const itemQuery = useDatasetItemQuery(
    sourceRun?.dataset_id,
    sourceRun?.dataset_version_id,
    sourceItemId
  )
  const sourceItem = itemQuery.data
  const baselineResultsQuery = useRagEvaluationResultsQuery(
    sourceRunId,
    { limit: 100, dataset_item_id: sourceItemId },
    { enabled: Boolean(sourceRunId && sourceItemId) }
  )

  const datasourcesQuery = useDataSourcesQuery(
    { page: 1, limit: 100, sort: '-created_at' },
    { enabled: adapter === 'knowledge_base' }
  )
  const targetsQuery = useRagTargetsQuery(
    { page: 1, limit: 100 },
    { enabled: adapter === 'http_target' }
  )
  const playgroundMutation = useRunRagPlayground()

  useEffect(() => {
    if (!sourceRun || hydratedRunRef.current === sourceRun.id) return
    hydratedRunRef.current = sourceRun.id
    const retrieval = sourceRun.retrieval_config || {}
    const snapshot = sourceRun.config_snapshot || {}
    const tuning = snapshot.tuning || {}

    if (sourceRun.adapter && sourceRun.adapter !== 'byo_trace') {
      setAdapter(sourceRun.adapter)
    }
    if (sourceRun.target_id) setTargetId(String(sourceRun.target_id))
    if (retrieval.datasource_id) setDatasourceId(String(retrieval.datasource_id))
    if (sourceRun.execution_mode) setExecutionMode(sourceRun.execution_mode)

    const initTopK = tuning.top_k ?? retrieval.top_k
    if (initTopK != null) setTopK(String(initTopK))
    const initRetMode = tuning.retrieval_mode ?? retrieval.retrieval_mode
    if (initRetMode) setRetrievalMode(initRetMode)
    const initAlpha = tuning.hybrid_alpha ?? retrieval.hybrid_alpha
    if (initAlpha != null) setHybridAlpha(String(initAlpha))
    const initThreshold = tuning.score_threshold ?? retrieval.score_threshold
    if (initThreshold != null) setScoreThreshold(String(initThreshold))
    const initSynth = tuning.synthesis_mode ?? retrieval.synthesis_mode
    if (initSynth) setSynthesisMode(initSynth)
    const initTemp = tuning.temperature ?? retrieval.temperature
    if (initTemp != null) setTemperature(String(initTemp))
    const initPrompt = tuning.prompt_template ?? retrieval.prompt_template
    if (initPrompt) setPromptTemplate(initPrompt)
    if (retrieval.system_prompt) setSystemPrompt(String(retrieval.system_prompt))
    const initMatch = tuning.evidence_match_mode ?? retrieval.evidence_match_mode
    if (initMatch) setEvidenceMatchMode(initMatch)
    if (Array.isArray(snapshot.judge_metrics) && snapshot.judge_metrics.length > 0) {
      setJudgeMetrics(snapshot.judge_metrics)
    }
    if (Array.isArray(snapshot.metrics)) {
      setIncludeRetrievalMetrics(snapshot.metrics.length > 0)
    }
  }, [sourceRun])

  useEffect(() => {
    if (!sourceItem || hydratedItemRef.current === sourceItem.id) return
    hydratedItemRef.current = sourceItem.id
    setQuery(sourceItem.query || '')
    setGoldAnswer(sourceItem.gold_answer || '')
    const meta = sourceItem.item_metadata || {}
    setExpectedBehavior(meta.expected_behavior === 'abstain' ? 'abstain' : 'answer')
    const evLines = (sourceItem.gold_evidence || [])
      .map(entry => (typeof entry === 'string' ? entry : entry?.evidence_text))
      .filter(Boolean)
    setGoldEvidenceText(evLines.join('\n'))
    const assertions = meta.assertions || {}
    setMustContainText((assertions.must_contain_all || []).join(', '))
    setMustNotContainText((assertions.must_not_contain || []).join(', '))
    if (
      evLines.length > 0 ||
      (assertions.must_contain_all || []).length > 0 ||
      (assertions.must_not_contain || []).length > 0
    ) {
      setShowGoldExtras(true)
    }
  }, [sourceItem])

  const baselineMetrics = useMemo(() => {
    const map = {}
    for (const row of baselineResultsQuery.data?.items || []) {
      if (row?.metric_name) map[row.metric_name] = row
    }
    return map
  }, [baselineResultsQuery.data])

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

  const toggleJudgeMetric = key => {
    setJudgeMetrics(prev =>
      prev.includes(key) ? prev.filter(item => item !== key) : [...prev, key]
    )
  }

  const handleRun = async () => {
    setSubmitError('')
    const trimmedQuery = query.trim()
    if (!trimmedQuery) {
      setSubmitError('请输入测试问题（Query）')
      return
    }
    if (adapter === 'http_target' && !targetId) {
      setSubmitError('请选择第三方外部被测目标')
      return
    }
    const parsedTopK = Number(topK)
    if (!Number.isFinite(parsedTopK) || parsedTopK < 1 || parsedTopK > 50) {
      setSubmitError('top_k 需在 1–50 之间')
      return
    }
    const parsedAlpha = Number(hybridAlpha)
    const parsedThreshold = Number(scoreThreshold)
    const parsedTemp = Number(temperature)
    if (
      executionMode === 'query' &&
      adapter === 'knowledge_base' &&
      synthesisMode === 'llm' &&
      promptTemplate === 'custom' &&
      !systemPrompt.trim()
    ) {
      setSubmitError('自定义模板请填写 System Prompt')
      return
    }

    const goldEvidence = goldEvidenceText
      .split(/\r?\n/)
      .map(line => line.trim())
      .filter(Boolean)
      .map(evidence_text => ({ evidence_text }))
    const mustAll = splitCommaTerms(mustContainText)
    const mustNot = splitCommaTerms(mustNotContainText)
    const assertions =
      mustAll.length > 0 || mustNot.length > 0
        ? {
            ...(mustAll.length > 0 ? { must_contain_all: mustAll } : {}),
            ...(mustNot.length > 0 ? { must_not_contain: mustNot } : {}),
          }
        : null

    const requestPayload = {
      query: trimmedQuery,
      adapter,
      ...(adapter === 'http_target' && targetId ? { target_id: targetId } : {}),
      ...(adapter === 'knowledge_base' && datasourceId ? { datasource_id: datasourceId } : {}),
      ...(sourceItemId ? { dataset_item_id: sourceItemId } : {}),
      execution_mode: executionMode,
      top_k: Math.trunc(parsedTopK),
      retrieval_mode: retrievalMode,
      hybrid_alpha: Number.isFinite(parsedAlpha) ? parsedAlpha : 0.6,
      score_threshold: Number.isFinite(parsedThreshold) ? parsedThreshold : 0.0,
      synthesis_mode: synthesisMode,
      temperature: Number.isFinite(parsedTemp) ? parsedTemp : 0.1,
      prompt_template: promptTemplate,
      ...(promptTemplate === 'custom' && systemPrompt.trim()
        ? { system_prompt: systemPrompt.trim() }
        : {}),
      evidence_match_mode: evidenceMatchMode,
      include_retrieval_metrics: includeRetrievalMetrics,
      run_judge: runJudge,
      judge_metrics: runJudge && executionMode === 'query' ? judgeMetrics : [],
      gold_answer: goldAnswer.trim() || null,
      gold_evidence: goldEvidence,
      expected_behavior: expectedBehavior,
      assertions,
    }

    try {
      const response = await playgroundMutation.mutateAsync(requestPayload)
      const record = {
        id: `${response.trace_id}-${Date.now()}`,
        ranAt: new Date().toLocaleTimeString('zh-CN', { hour12: false }),
        paramsSummary: `${adapter} · ${executionMode} · top_k=${Math.trunc(parsedTopK)}`,
        result: response,
      }
      setHistory(prev => [record, ...prev].slice(0, 10))
      setSelectedHistoryIdx(0)
    } catch (err) {
      setSubmitError(getErrorMessage(err))
    }
  }

  const activeEntry = history[selectedHistoryIdx] || null
  const activeResult = activeEntry?.result || null
  const metricItems = activeResult ? Object.values(activeResult.metrics || {}) : []

  return (
    <section className="space-y-6">
      <div className="space-y-3">
        <Link
          to={sourceRunId ? `/rag-evaluations/${sourceRunId}` : '/rag-evaluations'}
          className="inline-flex items-center gap-1 text-sm text-gray-500 hover:text-gray-700"
        >
          <LuArrowLeft className="h-4 w-4" aria-hidden="true" />
          {sourceRunId ? '返回原评测 Run' : '返回 RAG 评测'}
        </Link>
        <PageHeader
          index="07B"
          eyebrow="Playground"
          title="单题 Playground 调试"
          description="针对单条 Badcase 或任意提问即时重跑检索与生成，实时查看中文指标得分与原 Run 变化对比。"
          actions={
            <Button
              variant="outline"
              icon={<LuBookOpen className="h-4 w-4" />}
              onClick={() => setGuideOpen(true)}
            >
              指标说明
            </Button>
          }
        />
      </div>

      {sourceRunId && sourceItemId ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-primary-200 bg-primary-50/70 px-4 py-2.5 text-xs text-primary-900">
          <span>
            已从 Badcase 带入：Run <strong className="font-mono">{shortId(sourceRunId)}</strong> ·{' '}
            <strong>{sourceItem?.item_key || shortId(sourceItemId)}</strong>
            {sourceRun?.dataset_name ? `（${sourceRun.dataset_name}）` : ''}
          </span>
          <Link
            to={`/rag-evaluations/${sourceRunId}/cases/${sourceItemId}`}
            className="inline-flex items-center gap-1 font-medium text-primary-700 underline hover:text-primary-800"
          >
            查看原 Case 详情
            <LuExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-[minmax(380px,420px)_minmax(0,1fr)]">
        <div className="space-y-4 rounded-xl border border-gray-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-gray-900">调试输入与调参</h2>

          <div>
            <label
              className="mb-1 block text-xs font-medium text-gray-700"
              htmlFor="playground-query"
            >
              测试问题（Query）
            </label>
            <textarea
              id="playground-query"
              rows={3}
              value={query}
              onChange={event => setQuery(event.target.value)}
              placeholder="输入用户提问，或从 Badcase 一键带入..."
              className="w-full rounded border border-gray-300 bg-white px-2.5 py-2 text-xs text-gray-900 focus:border-primary-500 focus:outline-none focus:ring-2 focus:ring-primary-500/20"
            />
          </div>

          <div className="space-y-3">
            <div>
              <span className="mb-1 block text-xs font-medium text-gray-700">期望行为</span>
              <Select
                options={EXPECTED_BEHAVIOR_OPTIONS}
                value={expectedBehavior}
                onChange={setExpectedBehavior}
                ariaLabel="期望行为"
              />
            </div>
            <div>
              <span className="mb-1 block text-xs font-medium text-gray-700">执行模式</span>
              <Select
                options={MODE_OPTIONS}
                value={executionMode}
                onChange={setExecutionMode}
                ariaLabel="执行模式"
              />
            </div>
          </div>

          <div>
            <label
              className="mb-1 block text-xs font-medium text-gray-700"
              htmlFor="playground-gold-answer"
            >
              参考答案（Gold Answer，可选，用于计算正确性）
            </label>
            <textarea
              id="playground-gold-answer"
              rows={2}
              value={goldAnswer}
              onChange={event => setGoldAnswer(event.target.value)}
              placeholder="填写业务标准答案..."
              className="w-full rounded border border-gray-300 bg-white px-2.5 py-2 text-xs text-gray-900 focus:border-primary-500 focus:outline-none focus:ring-2 focus:ring-primary-500/20"
            />
          </div>

          <div className="rounded border border-gray-200 bg-gray-50/60">
            <button
              type="button"
              onClick={() => setShowGoldExtras(prev => !prev)}
              className="flex w-full items-center justify-between px-3 py-2 text-left text-xs font-medium text-gray-700 hover:text-gray-900"
            >
              <span>参考证据与规则断言（可选）</span>
              <LuChevronDown
                className={`h-4 w-4 text-gray-400 transition-transform ${
                  showGoldExtras ? 'rotate-180' : ''
                }`}
              />
            </button>
            {showGoldExtras ? (
              <div className="space-y-3 border-t border-gray-200 p-3">
                <div>
                  <label
                    className="mb-1 block text-[11px] font-medium text-gray-700"
                    htmlFor="playground-gold-evidence"
                  >
                    参考证据（每行一条，用于检索命中率与召回率）
                  </label>
                  <textarea
                    id="playground-gold-evidence"
                    rows={3}
                    value={goldEvidenceText}
                    onChange={event => setGoldEvidenceText(event.target.value)}
                    placeholder="每行粘贴一条参考证据原文..."
                    className="w-full rounded border border-gray-300 bg-white px-2.5 py-1.5 text-xs text-gray-800 focus:border-primary-500 focus:outline-none"
                  />
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  <div>
                    <label
                      className="mb-1 block text-[11px] font-medium text-gray-700"
                      htmlFor="playground-must-contain"
                    >
                      必含关键词（逗号分隔）
                    </label>
                    <Input
                      id="playground-must-contain"
                      value={mustContainText}
                      onChange={setMustContainText}
                      placeholder="例如：7天, 原路退回"
                    />
                  </div>
                  <div>
                    <label
                      className="mb-1 block text-[11px] font-medium text-gray-700"
                      htmlFor="playground-must-not"
                    >
                      禁止词（逗号分隔）
                    </label>
                    <Input
                      id="playground-must-not"
                      value={mustNotContainText}
                      onChange={setMustNotContainText}
                      placeholder="例如：全额赔付"
                    />
                  </div>
                </div>
              </div>
            ) : null}
          </div>

          <div className="space-y-3">
            <div>
              <span className="mb-1 block text-xs font-medium text-gray-700">RAG 适配器</span>
              <Select
                options={ADAPTER_OPTIONS}
                value={adapter}
                onChange={setAdapter}
                ariaLabel="RAG 适配器"
              />
            </div>
            <div>
              <label
                className="mb-1 block text-xs font-medium text-gray-700"
                htmlFor="playground-top-k"
              >
                top_k（1–50）
              </label>
              <Input
                id="playground-top-k"
                type="number"
                value={topK}
                onChange={setTopK}
                placeholder="5"
              />
            </div>
          </div>

          {adapter === 'http_target' ? (
            <div className="space-y-2 rounded border border-gray-200 bg-gray-50/70 p-3">
              <span className="block text-xs font-medium text-gray-700">第三方外部被测目标</span>
              <Select
                ariaLabel="第三方外部被测目标"
                options={targetOptions}
                value={targetId}
                onChange={setTargetId}
                placeholder={targetsQuery.isLoading ? '加载中…' : '选择外部目标'}
              />
              {selectedTarget ? (
                <p className="text-[11px] text-gray-500">
                  探测能力：{targetCapabilityMeta(selectedTarget.detected_capability).label}
                </p>
              ) : null}
            </div>
          ) : null}

          {adapter === 'knowledge_base' ? (
            <div className="space-y-3 rounded border border-gray-200 bg-gray-50/50 p-3">
              <div>
                <span className="mb-1 block text-xs font-medium text-gray-700">
                  目标知识库数据源（可选）
                </span>
                <Select
                  options={datasourceOptions}
                  value={datasourceId}
                  onChange={setDatasourceId}
                  ariaLabel="目标知识库数据源"
                />
              </div>
              <div className="space-y-2.5">
                <div>
                  <span className="mb-1 block text-[11px] font-medium text-gray-700">检索模式</span>
                  <Select
                    options={RETRIEVAL_MODE_OPTIONS}
                    value={retrievalMode}
                    onChange={setRetrievalMode}
                    ariaLabel="检索模式"
                  />
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  {retrievalMode === 'hybrid' ? (
                    <div>
                      <label
                        className="mb-1 block text-[11px] font-medium text-gray-700"
                        htmlFor="playground-alpha"
                      >
                        向量权重（0–1）
                      </label>
                      <Input
                        id="playground-alpha"
                        type="number"
                        step="0.05"
                        value={hybridAlpha}
                        onChange={setHybridAlpha}
                      />
                    </div>
                  ) : null}
                  <div>
                    <label
                      className="mb-1 block text-[11px] font-medium text-gray-700"
                      htmlFor="playground-threshold"
                    >
                      相似度阈值
                    </label>
                    <Input
                      id="playground-threshold"
                      type="number"
                      step="0.05"
                      value={scoreThreshold}
                      onChange={setScoreThreshold}
                    />
                  </div>
                </div>
              </div>
              {executionMode === 'query' ? (
                <div className="space-y-2.5">
                  <div>
                    <span className="mb-1 block text-[11px] font-medium text-gray-700">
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
                    <div>
                      <span className="mb-1 block text-[11px] font-medium text-gray-700">
                        Prompt 模板
                      </span>
                      <Select
                        options={PROMPT_TEMPLATE_OPTIONS}
                        value={promptTemplate}
                        onChange={setPromptTemplate}
                        ariaLabel="Prompt 模板"
                      />
                    </div>
                  ) : null}
                </div>
              ) : null}
              {executionMode === 'query' &&
              synthesisMode === 'llm' &&
              promptTemplate === 'custom' ? (
                <textarea
                  rows={3}
                  value={systemPrompt}
                  onChange={event => setSystemPrompt(event.target.value)}
                  placeholder="输入自定义 System Prompt..."
                  className="w-full rounded border border-gray-300 bg-white px-2.5 py-1.5 text-xs text-gray-800"
                />
              ) : null}
            </div>
          ) : null}

          <div className="space-y-2.5 border-t border-gray-100 pt-3">
            <div>
              <span className="mb-1 block text-xs font-medium text-gray-700">证据匹配模式</span>
              <Select
                options={EVIDENCE_MATCH_MODE_OPTIONS}
                value={evidenceMatchMode}
                onChange={setEvidenceMatchMode}
                ariaLabel="证据匹配模式"
              />
            </div>
            {executionMode === 'query' ? (
              <>
                <Switch
                  label="同时计算检索指标（Hit Rate / MRR / Recall）"
                  checked={includeRetrievalMetrics}
                  onCheckedChange={setIncludeRetrievalMetrics}
                />
                <Switch
                  label="启用 LLM Judge 实时评分（关闭可 0 Token 极速试跑）"
                  checked={runJudge}
                  onCheckedChange={setRunJudge}
                />
                {runJudge ? (
                  <div className="space-y-1 pl-1">
                    {JUDGE_METRIC_OPTIONS.map(item => (
                      <Checkbox
                        key={item.key}
                        label={item.label}
                        checked={judgeMetrics.includes(item.key)}
                        onCheckedChange={() => toggleJudgeMetric(item.key)}
                      />
                    ))}
                  </div>
                ) : null}
              </>
            ) : null}
          </div>

          {submitError ? (
            <p
              role="alert"
              className="rounded border border-error-200 bg-error-50 p-2.5 text-xs text-error-700"
            >
              {submitError}
            </p>
          ) : null}

          <div className="space-y-1.5">
            <Button
              className="w-full"
              icon={<LuPlay className="h-4 w-4" />}
              loading={playgroundMutation.isPending}
              disabled={!query.trim() || playgroundMutation.isPending}
              title={!query.trim() ? '先输入问题' : undefined}
              onClick={handleRun}
            >
              立即运行调试
            </Button>
            {!query.trim() ? (
              <p className="text-center text-xs text-gray-500">先输入问题后即可开始调试</p>
            ) : null}
          </div>
        </div>

        <div className="min-w-0 space-y-4">
          {!activeResult ? (
            <div className="flex h-full min-h-[460px] flex-col items-center justify-center rounded-xl border border-dashed border-gray-300 bg-white p-8 text-center">
              <Empty
                title="准备好开始单题调试"
                description="在左侧输入问题并调整检索或生成参数，点击「立即运行调试」即可即时查看回答、引用片段与指标得分。"
              />
              <div className="mt-5 max-w-lg space-y-2.5">
                <p className="text-xs font-medium text-gray-500">
                  示例问题快捷填入（点击仅填入，不会自动提交）
                </p>
                <div className="flex flex-wrap items-center justify-center gap-2">
                  {SAMPLE_QUERIES.map(sample => (
                    <button
                      key={sample}
                      type="button"
                      onClick={() => {
                        setQuery(sample)
                        setSubmitError('')
                      }}
                      className="rounded-full border border-gray-200 bg-gray-50 px-3 py-1.5 text-xs text-gray-700 transition-colors hover:border-primary-300 hover:bg-primary-50 hover:text-primary-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
                    >
                      {sample}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <>
              <EpistemicBoundaryBanner boundary={activeResult.epistemic_boundary} />

              <div className="rounded-md border border-gray-200 bg-white p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge
                      variant={activeResult.execution_status === 'success' ? 'success' : 'error'}
                      size="sm"
                    >
                      {activeResult.execution_status === 'success' ? '执行成功' : '执行失败'}
                    </Badge>
                    {activeResult.symptom_tag ? (
                      <Badge variant="warning" size="sm">
                        症状：{symptomTagLabel(activeResult.symptom_tag)}
                      </Badge>
                    ) : null}
                    {activeResult.auto_root_cause ? (
                      <Badge variant="info" size="sm">
                        灰盒定责：{rootCauseLabel(activeResult.auto_root_cause)}
                      </Badge>
                    ) : null}
                    <span className="font-mono text-[11px] text-gray-500">
                      RAG {activeResult.latency_ms ?? '—'}ms · 总耗时{' '}
                      {activeResult.total_latency_ms}
                      ms
                    </span>
                  </div>
                  <Link
                    to={`/observability?rag_trace_id=${activeResult.trace_id}`}
                    className="inline-flex items-center gap-1 text-xs font-medium text-primary-600 hover:text-primary-700"
                  >
                    查看链路 Trace
                    <LuExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                  </Link>
                </div>

                {activeResult.error_message ? (
                  <p className="mt-2 rounded bg-error-50 p-2 text-xs text-error-700">
                    {activeResult.error_message}
                  </p>
                ) : null}

                {metricItems.length > 0 ? (
                  <div className="mt-4 grid gap-3 sm:grid-cols-2">
                    {metricItems.map(row => {
                      const info = metricMeta(row.metric_name)
                      const layer = metricLayerMeta(info.layer)
                      const statusMeta = resultStatusMeta(row.status)
                      const baseScore = baselineMetrics[row.metric_name]?.score
                      const delta = deltaText(baseScore, row.score)
                      return (
                        <div
                          key={row.metric_name}
                          className="rounded border border-gray-100 bg-gray-50 p-3"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <Badge variant={layer.variant} size="sm">
                                  {layer.label}
                                </Badge>
                                <span className="text-xs font-semibold text-gray-900">
                                  {info.zhName}
                                </span>
                                <MetricTooltip metricName={row.metric_name}>
                                  <span
                                    tabIndex={0}
                                    aria-label={`${info.zhName}指标说明`}
                                    className="inline-flex cursor-help items-center text-gray-400 hover:text-gray-600"
                                  >
                                    <LuInfo className="h-3.5 w-3.5" aria-hidden="true" />
                                  </span>
                                </MetricTooltip>
                              </div>
                              <p className="mt-0.5 font-mono text-[10px] text-gray-400">
                                {info.short} · {info.enName}
                              </p>
                            </div>
                            <Badge variant={statusMeta.variant} size="sm">
                              {statusMeta.label}
                            </Badge>
                          </div>
                          <div className="mt-2 flex items-baseline gap-2">
                            <span className="text-2xl font-bold text-gray-900">
                              {formatScore(row.score, 3)}
                            </span>
                            {delta ? (
                              <span
                                className={`font-mono text-xs font-medium ${
                                  delta.diff > 0
                                    ? 'text-success-700'
                                    : delta.diff < 0
                                      ? 'text-error-700'
                                      : 'text-gray-500'
                                }`}
                              >
                                {formatScore(baseScore, 2)} → {formatScore(row.score, 2)} (
                                {delta.text})
                              </span>
                            ) : null}
                          </div>
                          {row.skipped_reason ? (
                            <p className="mt-1 text-[11px] text-gray-500">
                              跳过原因：{row.skipped_reason}
                            </p>
                          ) : null}
                        </div>
                      )
                    })}
                  </div>
                ) : (
                  <p className="mt-3 text-xs text-gray-500">本次试跑未启用自动指标评分。</p>
                )}
              </div>

              <div className="rounded-md border border-gray-200 bg-white p-4 space-y-3">
                <h2 className="text-sm font-semibold text-gray-900">实际回答 vs 参考答案</h2>
                <div className="rounded border border-gray-100 bg-gray-50 p-3">
                  <p className="text-[11px] font-medium text-gray-500">RAG 实际输出</p>
                  <p className="mt-1 whitespace-pre-wrap text-sm text-gray-900">
                    {activeResult.answer || '—（无回答内容）'}
                  </p>
                </div>
                {goldAnswer.trim() ? (
                  <div className="rounded border border-gray-100 bg-white p-3">
                    <p className="text-[11px] font-medium text-gray-500">参考答案（Gold Answer）</p>
                    <p className="mt-1 whitespace-pre-wrap text-xs text-gray-700">{goldAnswer}</p>
                  </div>
                ) : null}
              </div>

              <div className="rounded-md border border-gray-200 bg-white p-4">
                <h2 className="text-sm font-semibold text-gray-900">
                  召回引用片段（{activeResult.retrieved_contexts?.length || 0} 条）
                </h2>
                {activeResult.retrieved_contexts?.length ? (
                  <ol className="mt-3 space-y-2.5">
                    {activeResult.retrieved_contexts.map((ctx, idx) => (
                      <li
                        key={`${ctx.chunk_id || ctx.document_id || idx}`}
                        className="rounded border border-gray-100 bg-gray-50 p-3"
                      >
                        <div className="flex flex-wrap items-center gap-2 text-[11px] text-gray-500">
                          <Badge size="sm">C{ctx.rank ?? idx + 1}</Badge>
                          {ctx.title ? <span className="font-medium">{ctx.title}</span> : null}
                          {typeof ctx.score === 'number' ? (
                            <span className="font-mono">score {formatScore(ctx.score, 3)}</span>
                          ) : null}
                          {ctx.chunk_id ? (
                            <span className="font-mono">chunk {shortId(ctx.chunk_id)}</span>
                          ) : null}
                        </div>
                        <p className="mt-1.5 whitespace-pre-wrap text-xs text-gray-800">
                          {ctx.content}
                        </p>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="mt-2 text-xs text-gray-500">
                    本次未返回检索引用片段（黑盒目标或空召回）；检索层与忠实度已诚实跳过，不伪造 0
                    分。
                  </p>
                )}
              </div>

              {history.length > 1 ? (
                <div className="rounded-md border border-gray-200 bg-white p-4">
                  <h2 className="text-sm font-semibold text-gray-900">
                    本次会话调试记录（最近 {history.length} 次）
                  </h2>
                  <div className="mt-2 space-y-1.5">
                    {history.map((entry, idx) => {
                      const active = idx === selectedHistoryIdx
                      const cScore = entry.result?.metrics?.answer_correctness?.score
                      const hitScore = entry.result?.metrics?.hit_rate?.score
                      return (
                        <button
                          key={entry.id}
                          type="button"
                          onClick={() => setSelectedHistoryIdx(idx)}
                          className={`flex w-full items-center justify-between rounded border px-3 py-2 text-left text-xs transition-colors ${
                            active
                              ? 'border-primary-300 bg-primary-50/70 text-primary-900'
                              : 'border-gray-100 bg-gray-50 text-gray-700 hover:bg-gray-100'
                          }`}
                        >
                          <span className="truncate">
                            #{history.length - idx} · {entry.ranAt} · {entry.paramsSummary}
                          </span>
                          <span className="ml-2 shrink-0 font-mono text-[11px]">
                            正确(C) {formatScore(cScore, 2)} · 命中(HIT) {formatScore(hitScore, 2)}
                          </span>
                        </button>
                      )
                    })}
                  </div>
                </div>
              ) : null}
            </>
          )}
        </div>
      </div>

      <MetricGuideDrawer open={guideOpen} onClose={() => setGuideOpen(false)} />
    </section>
  )
}
