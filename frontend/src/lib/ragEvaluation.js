/** RAG 评测工作台的数据映射与展示辅助（纯函数，便于单测）。 */

export const RUN_STATUS_META = {
  pending: { label: '排队中', variant: 'warning' },
  queued: { label: '排队中', variant: 'warning' },
  running: { label: '运行中', variant: 'info' },
  completed: { label: '已完成', variant: 'success' },
  partial_failed: { label: '部分失败', variant: 'warning' },
  failed: { label: '失败', variant: 'error' },
  cancelled: { label: '已取消', variant: 'default' },
}

const ACTIVE_RUN_STATUSES = new Set(['pending', 'queued', 'running'])
const RETRYABLE_TERMINAL_STATUSES = new Set(['failed', 'partial_failed', 'cancelled'])

/** 运行中 / 排队中的 Run 允许取消。 */
export function canCancelRun(run) {
  return Boolean(run && ACTIVE_RUN_STATUSES.has(run.status))
}

/** 失败、部分失败、已取消，或已完成但存在失败样本的 Run 允许重试失败样本。 */
export function canRetryRun(run) {
  if (!run) return false
  if (RETRYABLE_TERMINAL_STATUSES.has(run.status)) return true
  return run.status === 'completed' && Number(run.failed_items || 0) > 0
}

export const RESULT_STATUS_META = {
  evaluated: { label: '已评分', variant: 'success' },
  invalid: { label: 'invalid', variant: 'warning' },
  failed: { label: '失败', variant: 'error' },
  skipped: { label: '跳过', variant: 'default' },
}

export const METRIC_LABELS = {
  faithfulness: 'Faithfulness',
  faithfulness_strict: 'Faithfulness (Strict)',
  answer_correctness: 'Answer Correctness',
  answer_relevancy: 'Answer Relevancy',
  assertion_pass: 'Assertion Pass',
  hit_rate: 'Hit Rate',
  mrr: 'MRR',
  context_recall: 'Context Recall',
  context_precision_at_k: 'Context Precision@K',
  context_precision_ap_at_k: 'Context Precision (AP)',
}

export const METRIC_SHORT = {
  faithfulness: 'F',
  faithfulness_strict: 'F-Strict',
  answer_correctness: 'C',
  answer_relevancy: 'R',
  assertion_pass: 'ASSERT',
  hit_rate: 'HIT',
  mrr: 'MRR',
  context_recall: 'CR',
  context_precision_at_k: 'CP@K',
  context_precision_ap_at_k: 'AP@K',
}

export const METRIC_LAYER_META = {
  retrieval: { key: 'retrieval', label: '检索层', variant: 'info', badge: '确定性 · 0 费用' },
  generation: { key: 'generation', label: '生成层', variant: 'default', badge: 'LLM Judge' },
  rule: { key: 'rule', label: '规则防线', variant: 'warning', badge: '确定性断言' },
}

export const METRIC_META = {
  hit_rate: {
    name: 'hit_rate',
    zhName: '命中率',
    zhShort: '命中',
    enName: 'Hit Rate',
    short: 'HIT',
    layer: 'retrieval',
    method: '确定性匹配（0 LLM 费用）',
    range: '0–1（越高越好）',
    summary: 'Top-K 检索结果中是否至少命中 1 条参考证据',
    formula: '命中 ≥1 条得 1，未命中得 0；全量取均值',
    requires: '灰盒引用片段 + 考题 gold_evidence',
  },
  mrr: {
    name: 'mrr',
    zhName: '首位命中排名倒数',
    zhShort: '首位排名',
    enName: 'MRR',
    short: 'MRR',
    layer: 'retrieval',
    method: '确定性匹配（0 LLM 费用）',
    range: '0–1（越高越好）',
    summary: '首个命中参考证据的排名倒数，反映最相关片段排得有多靠前',
    formula: '1 / 首次命中排名（第 1 名得 1.0，第 2 名得 0.5，未命中得 0）',
    requires: '灰盒引用片段 + 考题 gold_evidence',
  },
  context_recall: {
    name: 'context_recall',
    zhName: '上下文召回率',
    zhShort: '召回',
    enName: 'Context Recall',
    short: 'CR',
    layer: 'retrieval',
    method: '确定性匹配（0 LLM 费用）',
    range: '0–1（越高越好）',
    summary: '考题所需的全部参考证据中，被检索成功召回的比例',
    formula: '命中的参考证据数 / 考题参考证据总数',
    requires: '灰盒引用片段 + 考题 gold_evidence',
  },
  context_precision_at_k: {
    name: 'context_precision_at_k',
    zhName: 'Top-K 精准率',
    zhShort: '精准@K',
    enName: 'Context Precision@K',
    short: 'CP@K',
    layer: 'retrieval',
    method: '确定性匹配（0 LLM 费用）',
    range: '0–1（越高越好）',
    summary: '召回的 Top-K 片段中有效证据所占比例，衡量检索噪声',
    formula: 'Top-K 中命中的有效片段数 / K',
    requires: '灰盒引用片段 + 考题 gold_evidence',
  },
  context_precision_ap_at_k: {
    name: 'context_precision_ap_at_k',
    zhName: '平均精准率',
    zhShort: 'AP@K',
    enName: 'Context Precision (AP@K)',
    short: 'AP@K',
    layer: 'retrieval',
    method: '确定性匹配（0 LLM 费用）',
    range: '0–1（越高越好）',
    summary: '兼顾命中比例与排序位置的精准率，有效片段排越靠前分越高',
    formula: '各命中位置的 Precision@i 平均值',
    requires: '灰盒引用片段 + 考题 gold_evidence',
  },
  faithfulness: {
    name: 'faithfulness',
    zhName: '忠实度',
    zhShort: '忠实',
    enName: 'Faithfulness',
    short: 'F',
    layer: 'generation',
    method: 'LLM Judge + 原文 Quote 校验',
    range: '0–1（越高越好）',
    summary: '回答中的事实陈述是否完全有检索上下文支撑（防幻觉）',
    formula: '有上下文支撑的陈述数 / 可核查陈述总数',
    requires: '灰盒引用片段（黑盒模式自动跳过，不伪造 0 分）',
  },
  faithfulness_strict: {
    name: 'faithfulness_strict',
    zhName: '严格忠实度',
    zhShort: '严忠实',
    enName: 'Faithfulness (Strict)',
    short: 'F-Strict',
    layer: 'generation',
    method: 'LLM Judge + 矛盾零容忍扣分',
    range: '0–1（越高越好）',
    summary: '更严苛的忠实度口径：出现与上下文直接矛盾的陈述即严格扣分',
    formula: '在基础忠实度上对矛盾（contradictory）陈述零容忍扣分',
    requires: '灰盒引用片段（Faithfulness v3 同步产出）',
  },
  answer_correctness: {
    name: 'answer_correctness',
    zhName: '答案正确性',
    zhShort: '正确',
    enName: 'Answer Correctness',
    short: 'C',
    layer: 'generation',
    method: 'LLM Judge 语义核查',
    range: '0–1（越高越好）',
    summary: '回答相对标准参考答案（Gold Answer）的事实准确度与要点完整度',
    formula: '综合事实匹配度、遗漏要点与错误事实扣分给出 0–1 分',
    requires: '黑盒 / 灰盒通用（需考题 gold_answer）',
  },
  answer_relevancy: {
    name: 'answer_relevancy',
    zhName: '答案相关性',
    zhShort: '相关',
    enName: 'Answer Relevancy',
    short: 'R',
    layer: 'generation',
    method: 'LLM Judge 语义核查',
    range: '0–1（越高越好）',
    summary: '回答是否直接切题回应用户问题，识别答非所问与套话',
    formula: '按回应切题度与完整度给出 0–1 分',
    requires: '黑盒 / 灰盒通用（仅需问题与回答）',
  },
  assertion_pass: {
    name: 'assertion_pass',
    zhName: '规则断言通过率',
    zhShort: '断言',
    enName: 'Assertion Pass',
    short: 'ASSERT',
    layer: 'rule',
    method: '确定性规则校验（0 LLM 费用）',
    range: '0–1（越高越好）',
    summary: '必含关键词、禁止话术与合规红线等规则断言的通过比例',
    formula: '通过全部断言的样本数 / 配置了断言的样本总数',
    requires: '黑盒 / 灰盒通用（需考题配置 assertions）',
  },
}

export const DIAGNOSTIC_METRIC_GUIDE = [
  {
    key: 'abstention_recall',
    zhName: '拒答召回率',
    enName: 'Abstention Recall',
    direction: '0%–100%（越高越好）',
    summary: '应当拒答（abstain）的题中，系统真正诚实拒答而未强行编造的比例',
    formula: '正确拒答题数 / 应拒答总题数',
  },
  {
    key: 'false_abstention_rate',
    zhName: '正常误拒率',
    enName: 'False Abstention Rate',
    direction: '0%–100%（越低越好）',
    summary: '应当正常作答（answer）的题中，系统误触发拒答导致漏答的比例',
    formula: '正常题被误拒数 / 应正常作答总题数',
  },
  {
    key: 'normal_answer_correctness_mean',
    zhName: '纯问答均分',
    enName: 'Normal Answer Correctness',
    direction: '0–1（越高越好）',
    summary: '剥离拒答负样本后，纯正常问答样本的答案正确性（C）均值，避免混算失真',
    formula: 'expected_behavior=answer 样本的 Answer Correctness 均值',
  },
  {
    key: 'gate_pass_rate',
    zhName: '门禁通过率',
    enName: 'Gate Pass Rate',
    direction: '0%–100%（越高越好）',
    summary: '全量已评估 Case 中，全部参与评估指标均达到设定阈值的样本占比',
    formula: '达标 Case 数 / 已完成门禁校验 Case 总数',
  },
  {
    key: 'judge_error_rate',
    zhName: 'Judge 误判率',
    enName: 'Judge Error Rate',
    direction: '0%–100%（越低越好）',
    summary: '人工确认复核中，被定责为 Judge 误判（judge_error）的比例，衡量裁判可信度',
    formula: '归因 judge_error 数 / 已确认人工复核总数',
  },
  {
    key: 'score_alignment',
    zhName: '人工分对齐 MAE 与偏差方向',
    enName: 'Human Alignment MAE & Bias',
    direction: 'MAE 越接近 0 越好',
    summary:
      '平均绝对误差（MAE）衡量裁判打分与人工打分的偏差幅度；偏差均值 >0 表示裁判偏宽、<0 表示裁判偏严',
    formula: 'MAE = mean(|Judge - Human|)，Bias = mean(Judge - Human)',
  },
]

export const JUDGE_METRICS = ['faithfulness', 'answer_correctness', 'answer_relevancy']

export const RETRIEVAL_METRICS = [
  'hit_rate',
  'mrr',
  'context_recall',
  'context_precision_at_k',
  'context_precision_ap_at_k',
]

const RETRIEVAL_MODE_LABELS = {
  hybrid: '混合检索',
  vector: '纯向量检索',
  keyword: '纯关键词检索',
}

const SYNTHESIS_MODE_LABELS = {
  extractive: 'FAQ 原文拼接（0 Token）',
  llm: 'LLM 基于上下文生成',
}

const PROMPT_TEMPLATE_LABELS = {
  strict_grounded: '严格依据证据（拒答优先）',
  concise_cs: '简明专业客服风格',
  custom: '自定义 Prompt',
}

export const EVIDENCE_MATCH_MODE_OPTIONS = [
  { value: 'exact', label: '严格匹配（exact，默认）' },
  { value: 'substring', label: '宽松子串匹配（substring，推荐外部灰盒）' },
  { value: 'token_f1', label: '词元重叠匹配（token_f1 ≥ 0.7）' },
]

export const EVIDENCE_MATCH_MODE_LABELS = {
  exact: '严格匹配（exact）',
  substring: '宽松子串（substring）',
  token_f1: '词元 F1（token_f1）',
}

export function evidenceMatchModeLabel(mode) {
  return EVIDENCE_MATCH_MODE_LABELS[mode] || EVIDENCE_MATCH_MODE_LABELS.exact
}

export const GRAYBOX_ROOT_CAUSE_LABELS = {
  kb_gap: '知识库缺口',
  retrieval_miss: '检索漏召回',
  ranking_truncation: 'Top-K 排序截断',
  chunking_fragmentation: '切片过碎 / 不完整',
  context_hallucination: '偏离上下文幻觉',
  conflict_undisclosed: '文档冲突未披露',
}

export function runStatusMeta(status) {
  return RUN_STATUS_META[status] || { label: status || '未知', variant: 'default' }
}

export function resultStatusMeta(status) {
  return RESULT_STATUS_META[status] || { label: status || '未知', variant: 'default' }
}

export function metricLabel(name) {
  return METRIC_LABELS[name] || name
}

export function metricShort(name) {
  return METRIC_SHORT[name] || name
}

export function metricLayerMeta(layer) {
  return METRIC_LAYER_META[layer] || METRIC_LAYER_META.generation
}

/** 指标完整元数据（含中文名、简称、层级、口径与适用条件；未知指标安全回退）。 */
export function metricMeta(name) {
  if (METRIC_META[name]) return METRIC_META[name]
  const fallback = String(name || '未知指标')
  return {
    name: fallback,
    zhName: metricLabel(fallback),
    zhShort: metricShort(fallback),
    enName: metricLabel(fallback),
    short: metricShort(fallback),
    layer: 'generation',
    method: '评测指标',
    range: '0–1（越高越好）',
    summary: '',
    formula: '',
    requires: '',
  }
}

export function metricZhName(name) {
  return metricMeta(name).zhName
}

/** 聚合里的指标均值；缺失返回 null（页面显示 —，不伪装成 0）。 */
export function metricMean(aggregate, metricName) {
  const value = aggregate?.metrics?.[metricName]?.mean
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

/** 指标汇总行（F/C/R 顺序固定；缺失指标也返回，值为 null）。 */
export function judgeMetricRows(aggregate) {
  return JUDGE_METRICS.map(name => {
    const meta = metricMeta(name)
    return {
      name,
      label: metricLabel(name),
      short: metricShort(name),
      zhName: meta.zhName,
      zhShort: meta.zhShort,
      layer: meta.layer,
      summary: meta.summary,
      mean: metricMean(aggregate, name),
      evaluated: aggregate?.metrics?.[name]?.evaluated ?? 0,
      invalid: aggregate?.metrics?.[name]?.invalid ?? 0,
      failed: aggregate?.metrics?.[name]?.failed ?? 0,
      skipped: aggregate?.metrics?.[name]?.skipped ?? 0,
      coverage: aggregate?.metrics?.[name]?.coverage ?? 0,
      skipReasons: aggregate?.metrics?.[name]?.skip_reasons || {},
    }
  })
}

/** 检索指标汇总行（只返回本次 aggregate 中包含的检索指标）。 */
export function retrievalMetricRows(aggregate) {
  const metrics = aggregate?.metrics || {}
  return RETRIEVAL_METRICS.filter(name => Object.prototype.hasOwnProperty.call(metrics, name)).map(
    name => {
      const meta = metricMeta(name)
      return {
        name,
        label: metricLabel(name),
        short: metricShort(name),
        zhName: meta.zhName,
        zhShort: meta.zhShort,
        layer: meta.layer,
        summary: meta.summary,
        mean: metricMean(aggregate, name),
        evaluated: metrics[name]?.evaluated ?? 0,
        invalid: metrics[name]?.invalid ?? 0,
        failed: metrics[name]?.failed ?? 0,
        skipped: metrics[name]?.skipped ?? 0,
        coverage: metrics[name]?.coverage ?? 0,
        skipReasons: metrics[name]?.skip_reasons || {},
      }
    }
  )
}

/** 从 Run 的 retrieval_config + config_snapshot 提取可读调参快照（供详情与对比页使用）。 */
export function extractRunTuningParams(run) {
  if (!run) return []
  const retrieval = run.retrieval_config || {}
  const snapshot = run.config_snapshot || {}
  const tuning = snapshot.tuning || {}

  const topK = tuning.top_k ?? retrieval.top_k ?? 5
  const split = snapshot.split ?? retrieval.split ?? 'test'
  const category = tuning.category ?? snapshot.category ?? retrieval.category ?? '全部'
  const precisionMode = tuning.precision_mode ?? retrieval.precision_mode ?? 'at_k'
  const retrievalMode = tuning.retrieval_mode ?? retrieval.retrieval_mode ?? 'hybrid'
  const hybridAlpha = tuning.hybrid_alpha ?? retrieval.hybrid_alpha ?? 0.6
  const scoreThreshold = tuning.score_threshold ?? retrieval.score_threshold ?? 0
  const evidenceMatchMode = tuning.evidence_match_mode ?? retrieval.evidence_match_mode ?? null
  const synthesisMode = tuning.synthesis_mode ?? retrieval.synthesis_mode ?? 'extractive'
  const temperature = tuning.temperature ?? retrieval.temperature ?? 0.1
  const promptTemplate = tuning.prompt_template ?? retrieval.prompt_template ?? 'strict_grounded'

  const rows = [
    { key: 'split', label: '数据切片', value: String(split) },
    { key: 'category', label: '分类筛选', value: String(category || '全部') },
    { key: 'top_k', label: 'Top-K', value: String(topK) },
    {
      key: 'retrieval_mode',
      label: '检索模式',
      value: RETRIEVAL_MODE_LABELS[retrievalMode] || String(retrievalMode),
    },
    ...(retrievalMode === 'hybrid'
      ? [
          {
            key: 'hybrid_alpha',
            label: '向量权重',
            value: Number(hybridAlpha).toFixed(2),
          },
        ]
      : []),
    {
      key: 'score_threshold',
      label: '相似度阈值',
      value: Number(scoreThreshold).toFixed(2),
    },
    {
      key: 'precision_mode',
      label: 'Precision 口径',
      value: precisionMode === 'ap' ? 'AP@K' : 'P@K',
    },
    ...(evidenceMatchMode
      ? [
          {
            key: 'evidence_match_mode',
            label: '证据匹配模式',
            value: evidenceMatchModeLabel(evidenceMatchMode),
          },
        ]
      : []),
  ]

  if (run.execution_mode === 'query') {
    rows.push({
      key: 'synthesis_mode',
      label: '生成模式',
      value: SYNTHESIS_MODE_LABELS[synthesisMode] || String(synthesisMode),
    })
    if (synthesisMode === 'llm') {
      rows.push(
        { key: 'temperature', label: '生成温度', value: Number(temperature).toFixed(2) },
        {
          key: 'prompt_template',
          label: '回答模板',
          value: PROMPT_TEMPLATE_LABELS[promptTemplate] || String(promptTemplate),
        }
      )
    }
  }
  return rows
}

export function formatScore(value, digits = 3) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return value.toFixed(digits)
}

export function formatPercent(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${Math.round(value * 100)}%`
}

export function shortId(value, length = 8) {
  if (!value) return '—'
  return String(value).slice(0, length)
}

export function itemDisplayLabel(item) {
  if (!item) return '—'
  if (item.item_key) return item.item_key
  if (item.query) return item.query
  return shortId(item.id)
}

/** 把逐指标结果按 dataset_item_id 聚合成 case 行。 */
export function groupResultsByItem(results = []) {
  const map = new Map()
  for (const row of results) {
    const key = row?.dataset_item_id || row?.id
    if (!key) continue
    if (!map.has(key)) {
      map.set(key, {
        itemId: key,
        metrics: {},
        traceId: null,
        invalidCount: 0,
        failedCount: 0,
        skippedCount: 0,
      })
    }
    const entry = map.get(key)
    if (row.metric_name) entry.metrics[row.metric_name] = row
    if (row.trace_id) entry.traceId = row.trace_id
    if (row.status === 'invalid') entry.invalidCount += 1
    if (row.status === 'failed') entry.failedCount += 1
    if (row.status === 'skipped') entry.skippedCount += 1
  }
  return Array.from(map.values()).sort((left, right) =>
    String(left.itemId).localeCompare(String(right.itemId))
  )
}

export function caseKnownIssue(caseRow) {
  if (!caseRow) return null
  const invalid = Object.values(caseRow.metrics || {}).find(row => row.status === 'invalid')
  if (invalid) {
    return invalid.invalid_reason || 'contract_violation'
  }
  const failed = Object.values(caseRow.metrics || {}).find(row => row.status === 'failed')
  if (failed) {
    return failed.error_message || 'execution_failed'
  }
  return null
}

export function invalidReasonLabel(reason) {
  if (!reason) return '—'
  const mapping = {
    contract_violation: '输出契约不合法（已标 invalid，不计入均值）',
    no_scorable_claims: '没有可评分 claim（跳过）',
    no_claims: '没有 claims（跳过）',
  }
  return mapping[reason] || reason
}

/** Run 级别的 known issues（用于 Beta 面板与详情页提示）。 */
export function runKnownIssues(run) {
  if (!run) return []
  const issues = []
  if (run.invalid_items > 0) {
    issues.push({
      key: 'invalid',
      label: 'invalid 结果',
      count: run.invalid_items,
      hint: 'Judge 输出未通过契约校验，已标 invalid；不参与均值，人工复核可覆盖。',
    })
  }
  if (run.failed_items > 0) {
    issues.push({
      key: 'failed',
      label: '执行失败',
      count: run.failed_items,
      hint: '调用或解析失败；可在原 Run 上重试失败样本（P0 暂未提供按钮）。',
    })
  }
  if (run.skipped_items > 0) {
    issues.push({
      key: 'skipped',
      label: '跳过',
      count: run.skipped_items,
      hint: '缺少可评分内容（如 no_scorable_claims），不参与均值。',
    })
  }
  if (run.unprocessed_items > 0) {
    issues.push({
      key: 'unprocessed',
      label: '未处理',
      count: run.unprocessed_items,
      hint: '任务中断或超出 limit；未产生结果。',
    })
  }
  return issues
}

/** 从 Faithfulness 结果 details 中取 claims（兼容 details.claims 与 agent_contract）。 */
export function claimsOf(result) {
  const details = result?.details || {}
  const claims = details.claims
  if (Array.isArray(claims)) return claims
  const nested = details.agent_contract?.claims
  return Array.isArray(nested) ? nested : []
}

/** 从 claim 的 evidence_refs 中取 quote 文本。 */
export function quotesOf(claim) {
  const refs = Array.isArray(claim?.evidence_refs) ? claim.evidence_refs : []
  return refs
    .map(ref => (typeof ref === 'string' ? ref : ref?.quote))
    .filter(value => typeof value === 'string' && value.trim())
}

export function claimSupportMeta(status) {
  if (status === 'supported') return { label: 'supported', variant: 'success' }
  if (status === 'unsupported') return { label: 'unsupported', variant: 'error' }
  if (status === 'insufficient_evidence') {
    return { label: 'insufficient', variant: 'warning' }
  }
  return { label: status || '—', variant: 'default' }
}

export const CASE_DIFF_META = {
  improved: { label: '变好', variant: 'success' },
  regressed: { label: '变差', variant: 'error' },
  unchanged: { label: '不变', variant: 'default' },
  invalid: { label: 'invalid', variant: 'warning' },
  unprocessed: { label: '未处理', variant: 'default' },
}

export function caseDiffMeta(status) {
  return CASE_DIFF_META[status] || { label: status || '未知', variant: 'default' }
}

/** Case 级分数：按 F → C → R 取首个有效分数（用于展示/兼容）。 */
export function caseScore(caseRow) {
  for (const metric of JUDGE_METRICS) {
    const value = caseRow?.metrics?.[metric]?.score
    if (typeof value === 'number' && Number.isFinite(value)) return value
  }
  return null
}

/** 逐指标 base/target/delta（缺失侧为 null）。 */
export function caseMetricDeltas(baseCase, targetCase) {
  return JUDGE_METRICS.map(name => {
    const base = baseCase?.metrics?.[name]?.score
    const target = targetCase?.metrics?.[name]?.score
    return {
      name,
      short: metricShort(name),
      base: typeof base === 'number' ? base : null,
      target: typeof target === 'number' ? target : null,
      delta:
        typeof base === 'number' && typeof target === 'number'
          ? Number((target - base).toFixed(6))
          : null,
    }
  })
}

function meanScore(caseRow) {
  const values = JUDGE_METRICS.map(name => caseRow?.metrics?.[name]?.score).filter(
    value => typeof value === 'number' && Number.isFinite(value)
  )
  if (!values.length) return null
  return Number((values.reduce((sum, value) => sum + value, 0) / values.length).toFixed(6))
}

/**
 * 两 Run 的 Case diff：
 * - target 无结果 → unprocessed
 * - target 任一指标 invalid → invalid
 * - target 无有效分数 → unprocessed
 * - 按 F/C/R 中绝对变化最大的指标判定 improved/regressed/unchanged
 * - base 无有效分数但 target 有 → improved（备注）
 */
export function classifyCaseDiff(baseCase, targetCase, epsilon = 1e-6) {
  const baseScore = caseScore(baseCase)
  const targetMetrics = Object.values(targetCase?.metrics || {})
  if (!targetCase || targetMetrics.length === 0) {
    return {
      status: 'unprocessed',
      baseScore,
      targetScore: null,
      delta: null,
      deltas: caseMetricDeltas(baseCase, targetCase),
      driver: null,
      note: 'target 无结果',
    }
  }
  if (targetMetrics.some(metric => metric.status === 'invalid')) {
    return {
      status: 'invalid',
      baseScore,
      targetScore: caseScore(targetCase),
      delta: null,
      deltas: caseMetricDeltas(baseCase, targetCase),
      driver: null,
      note: 'target 有 invalid 指标',
    }
  }
  const targetScore = caseScore(targetCase)
  if (typeof targetScore !== 'number') {
    return {
      status: 'unprocessed',
      baseScore,
      targetScore: null,
      delta: null,
      deltas: caseMetricDeltas(baseCase, targetCase),
      driver: null,
      note: 'target 无有效分数',
    }
  }

  const deltas = caseMetricDeltas(baseCase, targetCase)
  const comparable = deltas.filter(row => row.delta !== null)
  const baseMean = meanScore(baseCase)
  const targetMean = meanScore(targetCase)
  const meanDelta =
    baseMean !== null && targetMean !== null ? Number((targetMean - baseMean).toFixed(6)) : null

  if (!comparable.length) {
    return {
      status: 'improved',
      baseScore,
      targetScore,
      delta: meanDelta,
      deltas,
      driver: null,
      note: 'base 无同指标分数',
    }
  }

  const driver = comparable.reduce((max, row) =>
    Math.abs(row.delta) > Math.abs(max.delta) ? row : max
  )
  if (Math.abs(driver.delta) <= epsilon) {
    return {
      status: 'unchanged',
      baseScore,
      targetScore,
      delta: 0,
      deltas,
      driver,
      note: '',
    }
  }
  const sign = driver.delta > 0 ? '+' : ''
  return {
    status: driver.delta > 0 ? 'improved' : 'regressed',
    baseScore,
    targetScore,
    delta: meanDelta,
    deltas,
    driver,
    note: `${driver.short} ${sign}${driver.delta.toFixed(3)}`,
  }
}

/** 指标 base/target/delta；优先展示双方存在的所有指标（Judge + 检索指标），任一侧缺失时 delta=null。 */
export function metricComparisonRows(baseAggregate, targetAggregate) {
  const baseMetrics = baseAggregate?.metrics || {}
  const targetMetrics = targetAggregate?.metrics || {}
  const activeRetrieval = RETRIEVAL_METRICS.filter(
    name =>
      Object.prototype.hasOwnProperty.call(baseMetrics, name) ||
      Object.prototype.hasOwnProperty.call(targetMetrics, name)
  )
  return [...JUDGE_METRICS, ...activeRetrieval].map(name => {
    const meta = metricMeta(name)
    const base = metricMean(baseAggregate, name)
    const target = metricMean(targetAggregate, name)
    return {
      name,
      label: metricLabel(name),
      short: metricShort(name),
      zhName: meta.zhName,
      zhShort: meta.zhShort,
      layer: meta.layer,
      summary: meta.summary,
      base,
      target,
      delta:
        typeof base === 'number' && typeof target === 'number'
          ? Number((target - base).toFixed(6))
          : null,
    }
  })
}

/** Case diff 计数（按分类）。 */
export function countCaseDiff(rows = []) {
  const counts = { improved: 0, regressed: 0, unchanged: 0, invalid: 0, unprocessed: 0 }
  for (const row of rows) {
    if (counts[row.diff.status] !== undefined) counts[row.diff.status] += 1
  }
  return counts
}

/** 对比所需的 Run 配置快照（缺失字段为 null）。 */
export function comparisonConfig(run) {
  const retrieval = run?.retrieval_config || {}
  const snapshot = run?.config_snapshot || {}
  return {
    datasetId: run?.dataset_id ?? null,
    versionId: run?.dataset_version_id ?? null,
    adapter: run?.adapter ?? null,
    mode: run?.execution_mode ?? null,
    topK: retrieval.top_k ?? snapshot.top_k ?? null,
  }
}

/**
 * 是否同配置比较：同 dataset + version + adapter + mode；
 * top_k 双方可得时必须相等；任一侧不可得时按保守口径视为同配置（提示更强，避免把噪声当效果）。
 */
export function isSameConfigComparison(base, target) {
  if (!base || !target) return false
  const left = comparisonConfig(base)
  const right = comparisonConfig(target)
  if (!left.datasetId || !right.datasetId) return false
  if (left.datasetId !== right.datasetId) return false
  if (left.versionId !== right.versionId) return false
  if (!left.adapter || left.adapter !== right.adapter) return false
  if (!left.mode || left.mode !== right.mode) return false
  if (left.topK === null || right.topK === null) return true
  return left.topK === right.topK
}

export const DEFAULT_GATE_THRESHOLDS = {
  faithfulness: 0.85,
  answer_correctness: 0.8,
  answer_relevancy: 0.8,
  assertion_pass: 1.0,
  hit_rate: 0.85,
  mrr: 0.7,
  context_recall: 0.8,
  context_precision_at_k: 0.7,
  context_precision_ap_at_k: 0.7,
}

export const SYMPTOM_TAG_OPTIONS = [
  { value: 'fact_error_or_fabrication', label: '事实错误 / 编造' },
  { value: 'missing_condition', label: '漏答条件 / 分支' },
  { value: 'missed_abstention', label: '该拒未拒' },
  { value: 'false_abstention', label: '误拒答' },
  { value: 'off_topic', label: '答非所问 / 套话' },
  { value: 'self_contradiction', label: '首尾自相矛盾' },
  { value: 'policy_violation', label: '合规 / 断言违规' },
]

export function symptomTagLabel(code) {
  if (!code) return '—'
  return SYMPTOM_TAG_OPTIONS.find(option => option.value === code)?.label || code
}

export const PROBE_TYPE_OPTIONS = [
  { value: 'single_fact', label: '单一事实核查' },
  { value: 'paraphrase_colloquial', label: '口语同义改写' },
  { value: 'multi_hop', label: '多跳条件组合' },
  { value: 'conditional_ambiguous', label: '边界 / 前提条件' },
  { value: 'unanswerable_abstention', label: '知识边界拒答' },
  { value: 'compliance_redline', label: '合规 / 红线断言' },
]

export function probeTypeLabel(code) {
  if (!code) return '未分类'
  if (code === 'unclassified') return '未标注探针'
  return PROBE_TYPE_OPTIONS.find(option => option.value === code)?.label || code
}

export const EXPECTED_BEHAVIOR_OPTIONS = [
  { value: 'answer', label: '正常作答（answer）' },
  { value: 'abstain', label: '应当拒答（abstain）' },
]

export const SOURCE_ORIGIN_OPTIONS = [
  { value: 'real_dialogue_cleaned', label: '真实对话清洗' },
  { value: 'kb_synthetic', label: '知识库合成' },
  { value: 'adversarial_abstention', label: '对抗 / 拒答负样本' },
]

export const TARGET_CAPABILITY_META = {
  unknown: { label: '待探测', variant: 'default' },
  blackbox: { label: '黑盒（仅答复）', variant: 'warning' },
  graybox: { label: '灰盒（含引用片段）', variant: 'success' },
}

export function targetCapabilityMeta(capability) {
  return TARGET_CAPABILITY_META[capability] || TARGET_CAPABILITY_META.unknown
}

/** 解析 BYO-Traces 输入文本（支持 JSON 数组或逐行 JSONL）。 */
export function parseByoTracesInput(rawText) {
  const text = String(rawText || '').trim()
  if (!text) {
    return { traces: [], withContextsCount: 0, error: '' }
  }

  let rows = []
  try {
    if (text.startsWith('[')) {
      const parsed = JSON.parse(text)
      if (!Array.isArray(parsed)) {
        return { traces: [], withContextsCount: 0, error: 'JSON 根节点必须是数组' }
      }
      rows = parsed
    } else if (text.startsWith('{') && !text.includes('\n')) {
      rows = [JSON.parse(text)]
    } else {
      const lines = text
        .split(/\r?\n/)
        .map(line => line.trim())
        .filter(Boolean)
      rows = lines.map(line => JSON.parse(line))
    }
  } catch (err) {
    return {
      traces: [],
      withContextsCount: 0,
      error: `JSON / JSONL 解析失败：${err?.message || '格式无效'}`,
    }
  }

  const normalized = []
  let withContextsCount = 0
  for (let idx = 0; idx < rows.length; idx += 1) {
    const entry = rows[idx]
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
      return {
        traces: [],
        withContextsCount: 0,
        error: `第 ${idx + 1} 条日志不是合法对象`,
      }
    }
    const itemKey = entry.item_key ? String(entry.item_key).trim() : ''
    const query = entry.query ? String(entry.query).trim() : ''
    const answer = entry.answer != null ? String(entry.answer).trim() : ''
    if (!itemKey && !query) {
      return {
        traces: [],
        withContextsCount: 0,
        error: `第 ${idx + 1} 条日志缺少 item_key 或 query`,
      }
    }
    if (!answer) {
      return {
        traces: [],
        withContextsCount: 0,
        error: `第 ${idx + 1} 条日志缺少 answer`,
      }
    }
    const contexts = Array.isArray(entry.retrieved_contexts) ? entry.retrieved_contexts : []
    if (contexts.length > 0) withContextsCount += 1
    normalized.push({
      ...(itemKey ? { item_key: itemKey } : {}),
      ...(query ? { query } : {}),
      answer,
      retrieved_contexts: contexts,
      ...(typeof entry.latency_ms === 'number' ? { latency_ms: entry.latency_ms } : {}),
      ...(entry.model ? { model: String(entry.model) } : {}),
    })
  }

  return { traces: normalized, withContextsCount, error: '' }
}

export const ROOT_CAUSE_OPTIONS = [
  { value: 'retrieval_miss', label: '检索未召回' },
  { value: 'ranking_low', label: '召回排序靠后' },
  { value: 'hallucination', label: '模型幻觉 / 未忠实引用' },
  { value: 'kb_gap', label: '知识库缺口' },
  { value: 'judge_error', label: 'Judge 误判' },
  { value: 'other', label: '其他原因' },
]

export function rootCauseLabel(code) {
  if (!code) return '—'
  return (
    ROOT_CAUSE_OPTIONS.find(option => option.value === code)?.label ||
    GRAYBOX_ROOT_CAUSE_LABELS[code] ||
    code
  )
}

export const CASE_VERDICT_META = {
  pending: { label: '待复核', variant: 'default' },
  pass: { label: '人工通过', variant: 'success' },
  fail: { label: '确认 Badcase', variant: 'error' },
}

export function caseVerdictMeta(verdict) {
  return CASE_VERDICT_META[verdict] || CASE_VERDICT_META.pending
}

/** 解析 Run 的验收门禁阈值（aggregate.gate.thresholds / config_snapshot.thresholds > 默认值）。 */
export function resolveRunThresholds(run) {
  const fromGate = run?.aggregate?.gate?.thresholds
  const fromSnapshot = run?.config_snapshot?.thresholds
  const merged = { ...DEFAULT_GATE_THRESHOLDS }
  for (const source of [fromGate, fromSnapshot]) {
    if (!source || typeof source !== 'object') continue
    for (const [metric, value] of Object.entries(source)) {
      if (typeof value === 'number' && Number.isFinite(value)) {
        merged[metric] = value
      }
    }
  }
  return merged
}

/** 判断单条 Case 是否通过当前阈值门禁，并返回不达标指标明细。 */
export function evaluateCaseGate(caseRow, thresholds = DEFAULT_GATE_THRESHOLDS) {
  const metrics = caseRow?.metrics || {}
  const activeThresholds = thresholds || DEFAULT_GATE_THRESHOLDS
  const failedMetrics = []
  let checkedCount = 0
  let hasError = false

  for (const [metric, threshold] of Object.entries(activeThresholds)) {
    const entry = metrics[metric]
    if (!entry || typeof threshold !== 'number' || !Number.isFinite(threshold)) continue
    if (entry.status === 'invalid' || entry.status === 'failed') {
      hasError = true
      failedMetrics.push({ metric, score: entry.score ?? null, threshold, status: entry.status })
      continue
    }
    if (
      entry.status === 'evaluated' &&
      typeof entry.score === 'number' &&
      Number.isFinite(entry.score)
    ) {
      checkedCount += 1
      if (entry.score < threshold) {
        failedMetrics.push({ metric, score: entry.score, threshold, status: entry.status })
      }
    }
  }

  const isBadcase = hasError || failedMetrics.length > 0
  const passed = hasError ? false : checkedCount === 0 ? null : failedMetrics.length === 0
  return {
    passed,
    isBadcase,
    checkedCount,
    failedMetrics,
  }
}
