import { describe, expect, it } from 'vitest'
import {
  CLEAN_SAMPLE_OPTIONS,
  EVALUATION_SAMPLE_OPTIONS,
  estimateTaskRun,
  formatDurationEstimate,
} from './taskEstimate'

describe('taskEstimate', () => {
  it('estimates full cleaning run without sample limit', () => {
    const result = estimateTaskRun({ totalRecords: 100, sampleLimit: '', taskType: 'clean' })
    expect(result).toEqual({
      totalRecords: 100,
      effectiveCount: 100,
      estimatedCostCny: 1.5,
      estimatedSeconds: 150,
      isSampled: false,
    })
  })

  it('caps cleaning sample count when sampleLimit is smaller than total', () => {
    const result = estimateTaskRun({ totalRecords: 200, sampleLimit: '20', taskType: 'clean' })
    expect(result.effectiveCount).toBe(20)
    expect(result.estimatedCostCny).toBe(0.3)
    expect(result.isSampled).toBe(true)
  })

  it('caps full evaluation run at 100 items per batch', () => {
    const result = estimateTaskRun({ totalRecords: 250, sampleLimit: '', taskType: 'evaluate' })
    expect(result.effectiveCount).toBe(100)
    expect(result.estimatedCostCny).toBe(3)
    expect(result.estimatedSeconds).toBe(300)
    expect(result.isSampled).toBe(false)
  })

  it('uses sampleLimit when totalRecords is 0', () => {
    const result = estimateTaskRun({ totalRecords: 0, sampleLimit: '20', taskType: 'evaluate' })
    expect(result.effectiveCount).toBe(20)
    expect(result.isSampled).toBe(true)
  })

  it('formats duration estimates cleanly', () => {
    expect(formatDurationEstimate(0)).toBe('—')
    expect(formatDurationEstimate(30)).toBe('约 30 秒')
    expect(formatDurationEstimate(90)).toBe('约 2 分钟')
  })

  it('exposes sampling options', () => {
    expect(CLEAN_SAMPLE_OPTIONS.length).toBeGreaterThanOrEqual(3)
    expect(EVALUATION_SAMPLE_OPTIONS.length).toBeGreaterThanOrEqual(3)
  })
})
