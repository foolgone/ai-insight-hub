import { describe, expect, it, vi } from 'vitest'
import * as downloadLib from './download'
import {
  buildQaDatasetCsv,
  buildQaDatasetExportFilename,
  buildQaDatasetJsonPayload,
  triggerQaDatasetExport,
} from './qaDatasetExport'

describe('qaDatasetExport', () => {
  it('builds sanitized export filename', () => {
    expect(buildQaDatasetExportFilename('客服 QA/测试', 2, 'csv')).toBe('客服_QA_测试_v2.csv')
    expect(buildQaDatasetExportFilename('', null, 'json')).toBe('dataset_v1.json')
  })

  it('builds structured JSON payload with schema_version and items', () => {
    const payload = buildQaDatasetJsonPayload({
      dataset: { id: 'ds-1', name: '售后集', source_type: 'conv' },
      version: { id: 'ver-1', version: 1, status: 'published', checksum: 'abc' },
      items: [
        {
          item_key: 'Q01',
          query: '怎么退货？',
          gold_answer: '7 天无理由退货',
          gold_evidence: [{ evidence_text: '签收后 7 天内可申请无理由退货' }],
          category: '售后',
          split: 'test',
        },
      ],
    })
    expect(payload.schema_version).toBe('qa_dataset.export.v1')
    expect(payload.version.item_count).toBe(1)
    expect(payload.items[0].item_key).toBe('Q01')
    expect(payload.items[0].gold_evidence).toHaveLength(1)
  })

  it('builds UTF-8 BOM CSV with Excel formula injection protection', () => {
    const csv = buildQaDatasetCsv([
      {
        item_key: 'Q01',
        query: '=SUM(A1:A2)',
        gold_answer: '正常"回答"',
        category: '售后',
        difficulty: 'easy',
        source: 'manual',
        split: 'test',
        gold_evidence: [],
      },
    ])
    expect(csv.startsWith('\uFEFF')).toBe(true)
    expect(csv).toContain('"\'=SUM(A1:A2)"')
    expect(csv).toContain('"正常""回答"""')
  })

  it('triggers JSON and CSV browser downloads', () => {
    const spy = vi.spyOn(downloadLib, 'downloadTextFile').mockImplementation(() => {})
    const dataset = { id: 'ds-1', name: '售后集', source_type: 'conv' }
    const version = { id: 'ver-1', version: 2, status: 'published', checksum: 'xyz' }
    const items = [
      { item_key: 'Q01', query: '退货', gold_answer: '7天退货', gold_evidence: [], split: 'test' },
    ]

    expect(triggerQaDatasetExport({ dataset, version, items, format: 'json' })).toBe(
      '售后集_v2.json'
    )
    expect(triggerQaDatasetExport({ dataset, version, items, format: 'csv' })).toBe('售后集_v2.csv')
    expect(spy).toHaveBeenCalledTimes(2)
    spy.mockRestore()
  })
})
