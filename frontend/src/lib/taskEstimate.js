/**
 * 任务抽样与费用预估辅助函数（路线 B-2）。
 *
 * 费用按主流大模型常规对话（约 400–800 tokens/条）估算，仅用于发起前成本感知。
 */

export const CLEAN_SAMPLE_OPTIONS = [
  { label: '全量处理', value: '' },
  { label: '抽样 20 条试跑（推荐）', value: '20' },
  { label: '抽样 50 条试跑', value: '50' },
  { label: '抽样 100 条', value: '100' },
]

export const EVALUATION_SAMPLE_OPTIONS = [
  { label: '全量评估（单批上限 100 条）', value: '' },
  { label: '抽样 20 条试跑（推荐）', value: '20' },
  { label: '抽样 50 条试跑', value: '50' },
]

const UNIT_COST_CNY = {
  clean: 0.015,
  evaluate: 0.03,
}

const SECONDS_PER_ITEM = {
  clean: 1.5,
  evaluate: 3.0,
}

const EVALUATE_BATCH_CAP = 100

/**
 * 计算预计处理条数、预估费用（人民币）与预估耗时（秒）。
 *
 * @param {{ totalRecords?: number|null, sampleLimit?: number|string|null, taskType: 'clean'|'evaluate' }} params
 */
export function estimateTaskRun({ totalRecords = 0, sampleLimit = '', taskType }) {
  const safeTotal = Math.max(0, Number(totalRecords) || 0)
  const parsedLimit = sampleLimit ? Math.max(1, Number(sampleLimit)) : null
  const cap = taskType === 'evaluate' ? EVALUATE_BATCH_CAP : null

  let effectiveCount = safeTotal
  if (cap !== null && effectiveCount > cap) {
    effectiveCount = cap
  }
  if (parsedLimit !== null) {
    effectiveCount = safeTotal > 0 ? Math.min(effectiveCount, parsedLimit) : parsedLimit
  }

  const unitCost = UNIT_COST_CNY[taskType] ?? 0.02
  const unitSeconds = SECONDS_PER_ITEM[taskType] ?? 2.0
  const estimatedCostCny = Number((effectiveCount * unitCost).toFixed(2))
  const estimatedSeconds =
    effectiveCount > 0 ? Math.max(5, Math.round(effectiveCount * unitSeconds)) : 0

  return {
    totalRecords: safeTotal,
    effectiveCount,
    estimatedCostCny,
    estimatedSeconds,
    isSampled: parsedLimit !== null,
  }
}

/**
 * 将预估秒数格式化为简短中文耗时。
 * @param {number} seconds
 */
export function formatDurationEstimate(seconds) {
  if (!seconds || seconds <= 0) return '—'
  if (seconds < 60) return `约 ${seconds} 秒`
  const mins = Math.ceil(seconds / 60)
  return `约 ${mins} 分钟`
}
