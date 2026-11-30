import { describe, expect, it } from 'vitest'
import {
  CSV_TEMPLATE,
  buildItemsFromCsv,
  inferCsvMapping,
  parseCsv,
} from './qaDatasetCsv'

describe('qaDatasetCsv helpers', () => {
  it('解析 RFC 4180 CSV（BOM、双引号转义、引号内逗号与换行）', () => {
    const csv =
      '\uFEFFitem_key,query,gold_answer\r\n' +
      'Q01,"退款,多久到账？","审核通过后""3-5""个工作日\n原路退回"\r\n' +
      '\r\n' +
      'Q02,运费谁承担？,质量问题由商家承担'
    const { headers, rows } = parseCsv(csv)

    expect(headers).toEqual(['item_key', 'query', 'gold_answer'])
    expect(rows).toHaveLength(2)
    expect(rows[0]).toEqual(['Q01', '退款,多久到账？', '审核通过后"3-5"个工作日\n原路退回'])
    expect(rows[1]).toEqual(['Q02', '运费谁承担？', '质量问题由商家承担'])
  })

  it('按中英文表头自动推断默认映射', () => {
    const mapping = inferCsvMapping(['编号', '问题', '标准答案', '证据正文', '页码', '分类'])
    expect(mapping.item_key).toBe('编号')
    expect(mapping.query).toBe('问题')
    expect(mapping.gold_answer).toBe('标准答案')
    expect(mapping.evidence_text).toBe('证据正文')
    expect(mapping.page_number).toBe('页码')
    expect(mapping.category).toBe('分类')
    expect(mapping.document_id).toBe('')
  })

  it('按映射转换模板 CSV 为标准导入条目并组装 gold_evidence', () => {
    const { headers, rows } = parseCsv(CSV_TEMPLATE)
    const mapping = inferCsvMapping(headers)
    const items = buildItemsFromCsv(headers, rows, mapping)

    expect(items).toEqual([
      {
        item_key: 'Q001',
        query: '退款多久到账？',
        gold_answer: '审核通过后 3-5 个工作日原路退回。',
        gold_evidence: [
          {
            evidence_text: '退款将在审核通过后 3-5 个工作日内原路退回。',
            document_id: 'doc-refund',
            chunk_id: 'chunk-1',
            page_number: 1,
          },
        ],
        category: '售后',
        difficulty: 'easy',
        split: 'test',
      },
    ])
  })

  it('无证据正文时 gold_evidence 为空数组，split 默认 test', () => {
    const { headers, rows } = parseCsv('id,question\nQ10,支持开发票吗？')
    const mapping = inferCsvMapping(headers)
    const items = buildItemsFromCsv(headers, rows, mapping)

    expect(items).toEqual([
      {
        item_key: 'Q10',
        query: '支持开发票吗？',
        gold_answer: null,
        gold_evidence: [],
        category: null,
        difficulty: null,
        split: 'test',
      },
    ])
  })
})
