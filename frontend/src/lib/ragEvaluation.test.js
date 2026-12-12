import { describe, expect, it } from 'vitest'
import {
  canCancelRun,
  canRetryRun,
  caseDiffMeta,
  caseKnownIssue,
  caseScore,
  caseVerdictMeta,
  claimSupportMeta,
  classifyCaseDiff,
  countCaseDiff,
  DEFAULT_GATE_THRESHOLDS,
  evaluateCaseGate,
  evidenceMatchModeLabel,
  extractRunTuningParams,
  metricComparisonRows,
  claimsOf,
  formatPercent,
  formatScore,
  groupResultsByItem,
  invalidReasonLabel,
  isSameConfigComparison,
  itemDisplayLabel,
  METRIC_META,
  judgeMetricRows,
  metricLabel,
  metricLayerMeta,
  metricMean,
  metricMeta,
  metricShort,
  metricZhName,
  quotesOf,
  resolveRunThresholds,
  resultStatusMeta,
  retrievalMetricRows,
  ROOT_CAUSE_OPTIONS,
  rootCauseLabel,
  runKnownIssues,
  runStatusMeta,
  shortId,
  SYMPTOM_TAG_OPTIONS,
  symptomTagLabel,
  parseByoTracesInput,
  PROBE_TYPE_OPTIONS,
  probeTypeLabel,
  targetCapabilityMeta,
} from './ragEvaluation'

const AGGREGATE = {
  metrics: {
    faithfulness: {
      mean: 0.75,
      evaluated: 4,
      invalid: 1,
      failed: 0,
      skipped: 1,
      coverage: 0.8,
      skip_reasons: { no_scorable_claims: 1 },
    },
    answer_correctness: { mean: 0.9, evaluated: 5, invalid: 0, failed: 0, skipped: 0 },
    answer_relevancy: { mean: null, evaluated: 0, invalid: 2, failed: 0, skipped: 0 },
  },
}

describe('ragEvaluation helpers', () => {
  it('状态映射与未知回退', () => {
    expect(runStatusMeta('completed')).toEqual({ label: '已完成', variant: 'success' })
    expect(runStatusMeta('partial_failed')).toEqual({ label: '部分失败', variant: 'warning' })
    expect(runStatusMeta('unknown').label).toBe('unknown')
    expect(resultStatusMeta('invalid').variant).toBe('warning')
    expect(resultStatusMeta(undefined).label).toBe('未知')
  })

  it('取消与重试状态判定对齐后端状态机', () => {
    expect(canCancelRun({ status: 'pending' })).toBe(true)
    expect(canCancelRun({ status: 'queued' })).toBe(true)
    expect(canCancelRun({ status: 'running' })).toBe(true)
    expect(canCancelRun({ status: 'completed' })).toBe(false)
    expect(canCancelRun(null)).toBe(false)

    expect(canRetryRun({ status: 'failed', failed_items: 0 })).toBe(true)
    expect(canRetryRun({ status: 'partial_failed', failed_items: 1 })).toBe(true)
    expect(canRetryRun({ status: 'cancelled', failed_items: 0 })).toBe(true)
    expect(canRetryRun({ status: 'completed', failed_items: 1 })).toBe(true)
    expect(canRetryRun({ status: 'completed', failed_items: 0 })).toBe(false)
    expect(canRetryRun({ status: 'running', failed_items: 2 })).toBe(false)
    expect(canRetryRun(null)).toBe(false)
  })

  it('指标标签与均值（null 不伪装为 0）', () => {
    expect(metricLabel('faithfulness')).toBe('Faithfulness')
    expect(metricLabel('faithfulness_strict')).toBe('Faithfulness (Strict)')
    expect(metricLabel('custom')).toBe('custom')
    expect(metricShort('answer_correctness')).toBe('C')
    expect(metricShort('faithfulness_strict')).toBe('F-Strict')
    expect(metricZhName('hit_rate')).toBe('命中率')
    expect(metricZhName('faithfulness_strict')).toBe('严格忠实度')
    expect(metricZhName('custom')).toBe('custom')
    expect(metricMeta('hit_rate')).toMatchObject({
      zhName: '命中率',
      short: 'HIT',
      layer: 'retrieval',
    })
    expect(metricLayerMeta('retrieval')).toMatchObject({ label: '检索层', variant: 'info' })
    expect(Object.keys(METRIC_META)).toHaveLength(10)
    expect(metricMean(AGGREGATE, 'faithfulness')).toBe(0.75)
    expect(metricMean(AGGREGATE, 'answer_relevancy')).toBe(null)
    expect(metricMean(null, 'faithfulness')).toBe(null)
  })

  it('judgeMetricRows 固定 F/C/R 顺序并补齐缺失', () => {
    const rows = judgeMetricRows(AGGREGATE)
    expect(rows.map(row => row.short)).toEqual(['F', 'C', 'R'])
    expect(rows[0].invalid).toBe(1)
    expect(rows[2].mean).toBe(null)
    expect(judgeMetricRows(null)[0].mean).toBe(null)
  })

  it('格式化与 id 截断', () => {
    expect(formatScore(0.12345)).toBe('0.123')
    expect(formatScore(null)).toBe('—')
    expect(formatPercent(0.812)).toBe('81%')
    expect(formatPercent(undefined)).toBe('—')
    expect(shortId('abcdefghijkl')).toBe('abcdefgh')
    expect(shortId(null)).toBe('—')
  })

  it('item 展示标签优先 item_key → query → id', () => {
    expect(itemDisplayLabel({ item_key: 'Q1', query: 'q' })).toBe('Q1')
    expect(itemDisplayLabel({ query: '问题' })).toBe('问题')
    expect(itemDisplayLabel({ id: '123456789' })).toBe('12345678')
    expect(itemDisplayLabel(null)).toBe('—')
  })

  it('按 item 聚合结果并统计 invalid/failed/skipped', () => {
    const cases = groupResultsByItem([
      { dataset_item_id: 'b', metric_name: 'faithfulness', status: 'invalid', trace_id: 't1' },
      { dataset_item_id: 'b', metric_name: 'answer_correctness', status: 'evaluated' },
      { dataset_item_id: 'a', metric_name: 'faithfulness', status: 'failed' },
      { dataset_item_id: 'a', metric_name: 'answer_relevancy', status: 'skipped' },
      { id: 'orphan', metric_name: 'faithfulness', status: 'evaluated' },
      { metric_name: 'faithfulness', status: 'evaluated' },
    ])
    expect(cases.map(item => item.itemId)).toEqual(['a', 'b', 'orphan'])
    expect(cases[1].invalidCount).toBe(1)
    expect(cases[1].traceId).toBe('t1')
    expect(cases[0].failedCount).toBe(1)
    expect(cases[0].skippedCount).toBe(1)
  })

  it('case 已知问题与原因文案', () => {
    const invalid = {
      metrics: { faithfulness: { status: 'invalid', invalid_reason: 'contract_violation' } },
    }
    expect(caseKnownIssue(invalid)).toBe('contract_violation')
    expect(caseKnownIssue({ metrics: {} })).toBe(null)
    expect(invalidReasonLabel('contract_violation')).toContain('契约')
    expect(invalidReasonLabel('custom_reason')).toBe('custom_reason')
    expect(invalidReasonLabel(null)).toBe('—')
  })

  it('runKnownIssues 覆盖四类限制', () => {
    const issues = runKnownIssues({
      invalid_items: 2,
      failed_items: 1,
      skipped_items: 3,
      unprocessed_items: 4,
    })
    expect(issues.map(item => item.key)).toEqual(['invalid', 'failed', 'skipped', 'unprocessed'])
    expect(runKnownIssues({ invalid_items: 0 })).toEqual([])
    expect(runKnownIssues(null)).toEqual([])
  })

  it('claims/quotes 提取与支持状态映射', () => {
    expect(claimsOf({ details: { claims: [{ claim_id: 'cl1' }] } })).toHaveLength(1)
    expect(
      claimsOf({ details: { agent_contract: { claims: [{ claim_id: 'cl2' }] } } })
    ).toHaveLength(1)
    expect(claimsOf(null)).toEqual([])

    expect(
      quotesOf({
        evidence_refs: [{ quote: 'a' }, 'b', { quote: '  ' }, { other: 1 }],
      })
    ).toEqual(['a', 'b'])
    expect(quotesOf(null)).toEqual([])

    expect(claimSupportMeta('supported').variant).toBe('success')
    expect(claimSupportMeta('unsupported').variant).toBe('error')
    expect(claimSupportMeta('insufficient_evidence').label).toBe('insufficient')
    expect(claimSupportMeta(null).label).toBe('—')
  })
})

describe('Run comparison helpers', () => {
  it('caseScore prefers F then C then R', () => {
    expect(caseScore({ metrics: { faithfulness: { score: 0.7 } } })).toBe(0.7)
    expect(
      caseScore({
        metrics: {
          faithfulness: { score: null },
          answer_correctness: { score: 0.9 },
        },
      })
    ).toBe(0.9)
    expect(caseScore({ metrics: {} })).toBe(null)
    expect(caseScore(null)).toBe(null)
  })

  it('classifyCaseDiff covers all five statuses', () => {
    const base = { metrics: { faithfulness: { status: 'evaluated', score: 0.5 } } }
    expect(
      classifyCaseDiff(base, { metrics: { faithfulness: { status: 'evaluated', score: 0.8 } } })
        .status
    ).toBe('improved')
    expect(
      classifyCaseDiff(base, { metrics: { faithfulness: { status: 'evaluated', score: 0.2 } } })
        .status
    ).toBe('regressed')
    expect(
      classifyCaseDiff(base, { metrics: { faithfulness: { status: 'evaluated', score: 0.5 } } })
        .status
    ).toBe('unchanged')
    expect(
      classifyCaseDiff(base, { metrics: { faithfulness: { status: 'invalid' } } }).status
    ).toBe('invalid')
    expect(classifyCaseDiff(base, null).status).toBe('unprocessed')
    expect(classifyCaseDiff(base, { metrics: {} }).status).toBe('unprocessed')
    expect(
      classifyCaseDiff(null, { metrics: { faithfulness: { status: 'evaluated', score: 0.8 } } })
        .status
    ).toBe('improved')
  })

  it('classifyCaseDiff rounds delta to 6 decimals', () => {
    const result = classifyCaseDiff(
      { metrics: { faithfulness: { score: 0.1234567 } } },
      { metrics: { faithfulness: { score: 0.2234567 } } }
    )
    expect(result.delta).toBe(0.1)
  })

  it('metricComparisonRows returns base/target/delta with null when missing', () => {
    const rows = metricComparisonRows(
      { metrics: { faithfulness: { mean: 0.5 }, answer_correctness: { mean: 0.4 } } },
      { metrics: { faithfulness: { mean: 0.7 }, answer_relevancy: { mean: 0.6 } } }
    )
    expect(rows[0]).toMatchObject({ short: 'F', base: 0.5, target: 0.7, delta: 0.2 })
    expect(rows[1].delta).toBe(null)
    expect(rows[2].delta).toBe(null)
  })

  it('countCaseDiff aggregates statuses', () => {
    const counts = countCaseDiff([
      { diff: { status: 'improved' } },
      { diff: { status: 'improved' } },
      { diff: { status: 'invalid' } },
      { diff: { status: 'unprocessed' } },
    ])
    expect(counts).toEqual({ improved: 2, regressed: 0, unchanged: 0, invalid: 1, unprocessed: 1 })
    expect(caseDiffMeta('improved').label).toBe('变好')
    expect(caseDiffMeta('unknown').variant).toBe('default')
  })
})

describe('same-config comparison', () => {
  const base = {
    dataset_id: 'ds-1',
    dataset_version_id: 'v-1',
    adapter: 'mock',
    execution_mode: 'query',
    retrieval_config: { top_k: 3 },
  }

  it('同 dataset/version/adapter/mode/top_k → true', () => {
    expect(isSameConfigComparison(base, { ...base })).toBe(true)
  })

  it('top_k 不可得时按保守口径 → true', () => {
    expect(isSameConfigComparison(base, { ...base, retrieval_config: {} })).toBe(true)
  })

  it('adapter 或 top_k 不同 → false', () => {
    expect(isSameConfigComparison(base, { ...base, adapter: 'weknora' })).toBe(false)
    expect(isSameConfigComparison(base, { ...base, retrieval_config: { top_k: 5 } })).toBe(false)
    expect(isSameConfigComparison(base, { ...base, dataset_version_id: 'v-2' })).toBe(false)
  })

  it('缺少 Run → false', () => {
    expect(isSameConfigComparison(null, base)).toBe(false)
    expect(isSameConfigComparison(base, null)).toBe(false)
  })
})

describe('Phase 1 retrieval metrics and tuning snapshot helpers', () => {
  it('retrievalMetricRows 提取存在于 aggregate 中的检索指标', () => {
    const rows = retrievalMetricRows({
      metrics: {
        hit_rate: { mean: 0.9, evaluated: 10, coverage: 1.0 },
        mrr: { mean: 0.75, evaluated: 10, coverage: 1.0 },
        faithfulness: { mean: 0.85, evaluated: 10, coverage: 1.0 },
      },
    })
    expect(rows.map(r => r.name)).toEqual(['hit_rate', 'mrr'])
    expect(rows[0]).toMatchObject({ short: 'HIT', mean: 0.9 })
  })

  it('extractRunTuningParams 区分 extractive 与 llm 生成参数', () => {
    const llmRun = {
      execution_mode: 'query',
      retrieval_config: {
        top_k: 8,
        retrieval_mode: 'hybrid',
        hybrid_alpha: 0.75,
        score_threshold: 0.3,
      },
      config_snapshot: {
        split: 'valid',
        category: '售后',
        tuning: { synthesis_mode: 'llm', temperature: 0.2, prompt_template: 'concise_cs' },
      },
    }
    const params = extractRunTuningParams(llmRun)
    const byKey = Object.fromEntries(params.map(p => [p.key, p.value]))
    expect(byKey.split).toBe('valid')
    expect(byKey.category).toBe('售后')
    expect(byKey.top_k).toBe('8')
    expect(byKey.hybrid_alpha).toBe('0.75')
    expect(byKey.synthesis_mode).toBe('LLM 基于上下文生成')
    expect(byKey.temperature).toBe('0.20')
    expect(byKey.prompt_template).toBe('简明专业客服风格')
  })
})

describe('Phase 2 gate thresholds and review helpers', () => {
  it('resolveRunThresholds 优先使用 Run 快照与 gate 阈值并回退默认值', () => {
    const resolved = resolveRunThresholds({
      config_snapshot: { thresholds: { faithfulness: 0.9 } },
      aggregate: { gate: { thresholds: { hit_rate: 0.75 } } },
    })
    expect(resolved.faithfulness).toBe(0.9)
    expect(resolved.hit_rate).toBe(0.75)
    expect(resolved.answer_correctness).toBe(DEFAULT_GATE_THRESHOLDS.answer_correctness)
  })

  it('evaluateCaseGate 识别全部达标、低于阈值、invalid 与待评分', () => {
    const thresholds = { faithfulness: 0.85, hit_rate: 0.8 }
    expect(
      evaluateCaseGate(
        {
          metrics: {
            faithfulness: { status: 'evaluated', score: 0.9 },
            hit_rate: { status: 'evaluated', score: 0.8 },
          },
        },
        thresholds
      )
    ).toMatchObject({ passed: true, isBadcase: false, checkedCount: 2, failedMetrics: [] })

    expect(
      evaluateCaseGate(
        {
          metrics: {
            faithfulness: { status: 'evaluated', score: 0.6 },
            hit_rate: { status: 'evaluated', score: 0.9 },
          },
        },
        thresholds
      )
    ).toMatchObject({
      passed: false,
      isBadcase: true,
      failedMetrics: [{ metric: 'faithfulness', score: 0.6, threshold: 0.85, status: 'evaluated' }],
    })

    expect(
      evaluateCaseGate(
        { metrics: { faithfulness: { status: 'invalid', score: null } } },
        thresholds
      )
    ).toMatchObject({ passed: false, isBadcase: true })

    expect(
      evaluateCaseGate(
        { metrics: { faithfulness: { status: 'skipped', score: null } } },
        thresholds
      )
    ).toMatchObject({ passed: null, isBadcase: false, checkedCount: 0 })
  })

  it('rootCauseLabel 与 caseVerdictMeta 返回中文标签与徽章状态', () => {
    expect(ROOT_CAUSE_OPTIONS.length).toBeGreaterThanOrEqual(6)
    expect(rootCauseLabel('kb_gap')).toBe('知识库缺口')
    expect(rootCauseLabel(null)).toBe('—')
    expect(caseVerdictMeta('fail')).toEqual({ label: '确认 Badcase', variant: 'error' })
    expect(caseVerdictMeta('unknown')).toEqual({ label: '待复核', variant: 'default' })
  })

  it('Phase 4 Stage 2 标签映射与 parseByoTracesInput 校验', () => {
    expect(SYMPTOM_TAG_OPTIONS).toHaveLength(7)
    expect(symptomTagLabel('policy_violation')).toBe('合规 / 断言违规')
    expect(PROBE_TYPE_OPTIONS).toHaveLength(6)
    expect(probeTypeLabel('unanswerable_abstention')).toBe('知识边界拒答')
    expect(probeTypeLabel('unclassified')).toBe('未标注探针')
    expect(targetCapabilityMeta('graybox').variant).toBe('success')
    expect(targetCapabilityMeta('unknown').label).toBe('待探测')

    const arrayRes = parseByoTracesInput(
      JSON.stringify([
        { item_key: 'K1', answer: '7天退货', retrieved_contexts: [] },
        { query: '发票?', answer: '提供税号', retrieved_contexts: [{ content: '原文' }] },
      ])
    )
    expect(arrayRes.error).toBe('')
    expect(arrayRes.traces).toHaveLength(2)
    expect(arrayRes.withContextsCount).toBe(1)

    const jsonlRes = parseByoTracesInput(
      '{"item_key":"K1","answer":"7天退货"}\n{"query":"q2","answer":"a2"}'
    )
    expect(jsonlRes.error).toBe('')
    expect(jsonlRes.traces).toHaveLength(2)

    expect(parseByoTracesInput('{"item_key":"K1"}').error).toMatch(/缺少 answer/)
    expect(parseByoTracesInput('{"answer":"ok"}').error).toMatch(/缺少 item_key 或 query/)
    expect(parseByoTracesInput('not-json').error).toMatch(/解析失败/)
  })

  it('Phase 4 Stage 3 证据匹配标签、灰盒根因标签与 extractRunTuningParams', () => {
    expect(evidenceMatchModeLabel('exact')).toBe('严格匹配（exact）')
    expect(evidenceMatchModeLabel('substring')).toBe('宽松子串（substring）')
    expect(evidenceMatchModeLabel('token_f1')).toBe('词元 F1（token_f1）')

    expect(rootCauseLabel('kb_gap')).toBe('知识库缺口')
    expect(rootCauseLabel('retrieval_miss')).toBe('检索未召回')
    expect(rootCauseLabel('ranking_truncation')).toBe('Top-K 排序截断')
    expect(rootCauseLabel('chunking_fragmentation')).toBe('切片过碎 / 不完整')
    expect(rootCauseLabel('context_hallucination')).toBe('偏离上下文幻觉')
    expect(rootCauseLabel('conflict_undisclosed')).toBe('文档冲突未披露')

    const params = extractRunTuningParams({
      execution_mode: 'query',
      retrieval_config: { top_k: 5, evidence_match_mode: 'substring' },
      config_snapshot: { split: 'test', tuning: {} },
    })
    const byKey = Object.fromEntries(params.map(p => [p.key, p.value]))
    expect(byKey.evidence_match_mode).toBe('宽松子串（substring）')
  })
})
