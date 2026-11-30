/**
 * QA 数据集 CSV 解析与字段映射工具（纯函数）。
 * 输出结构与后端 QaDatasetImportRequest.items 对齐，复用现有导入与逐条校验接口。
 */

export const CSV_TARGET_FIELDS = [
  { key: 'item_key', label: '条目编号 (item_key)', required: true },
  { key: 'query', label: '问题 (query)', required: true },
  { key: 'gold_answer', label: '标准答案 (gold_answer)', required: false },
  { key: 'evidence_text', label: '证据正文 (evidence_text)', required: false },
  { key: 'document_id', label: '文档 ID (document_id)', required: false },
  { key: 'chunk_id', label: '分块 ID (chunk_id)', required: false },
  { key: 'page_number', label: '页码 (page_number)', required: false },
  { key: 'category', label: '分类 (category)', required: false },
  { key: 'difficulty', label: '难度 (difficulty)', required: false },
  { key: 'split', label: '划分 (split)', required: false },
]

export const CSV_TEMPLATE = [
  'item_key,query,gold_answer,evidence_text,document_id,chunk_id,page_number,category,difficulty,split',
  'Q001,退款多久到账？,审核通过后 3-5 个工作日原路退回。,退款将在审核通过后 3-5 个工作日内原路退回。,doc-refund,chunk-1,1,售后,easy,test',
].join('\n')

const HEADER_ALIASES = {
  item_key: ['item_key', 'itemkey', 'key', 'id', '编号', '条目编号', '样本编号'],
  query: ['query', 'question', '问题', '用户问题', '提问'],
  gold_answer: ['gold_answer', 'goldanswer', 'answer', '标准答案', '参考答案', '答案'],
  evidence_text: ['evidence_text', 'evidencetext', 'evidence', '证据', '证据正文', '参考证据'],
  document_id: ['document_id', 'documentid', 'doc_id', 'docid', '文档id', '文档编号'],
  chunk_id: ['chunk_id', 'chunkid', '分块id', '切片id'],
  page_number: ['page_number', 'pagenumber', 'page', '页码'],
  category: ['category', '分类', '类别'],
  difficulty: ['difficulty', '难度'],
  split: ['split', '划分', '数据集划分'],
}

/**
 * 解析 RFC 4180 CSV 文本（支持 UTF-8 BOM、双引号转义、引号内逗号与换行）。
 * @param {string} rawText
 * @returns {{ headers: string[], rows: string[][] }}
 */
export function parseCsv(rawText) {
  const text = String(rawText || '').replace(/^\uFEFF/, '')
  if (!text.trim()) return { headers: [], rows: [] }

  const records = []
  let row = []
  let field = ''
  let inQuotes = false

  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i]
    if (inQuotes) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          field += '"'
          i += 1
        } else {
          inQuotes = false
        }
      } else {
        field += ch
      }
      continue
    }

    if (ch === '"') {
      inQuotes = true
    } else if (ch === ',') {
      row.push(field)
      field = ''
    } else if (ch === '\r') {
      if (text[i + 1] === '\n') i += 1
      row.push(field)
      records.push(row)
      row = []
      field = ''
    } else if (ch === '\n') {
      row.push(field)
      records.push(row)
      row = []
      field = ''
    } else {
      field += ch
    }
  }

  row.push(field)
  records.push(row)

  const nonEmpty = records.filter(cols => cols.some(col => col.trim() !== ''))
  if (nonEmpty.length === 0) return { headers: [], rows: [] }

  const headers = nonEmpty[0].map(col => col.trim())
  const rows = nonEmpty.slice(1)
  return { headers, rows }
}

/**
 * 按表头名自动推断默认字段映射。
 * @param {string[]} headers
 * @returns {Record<string, string>}
 */
export function inferCsvMapping(headers = []) {
  const normalized = headers.map(header => ({
    raw: header,
    norm: header.trim().toLowerCase().replace(/\s+/g, ''),
  }))
  const mapping = {}
  for (const field of CSV_TARGET_FIELDS) {
    const aliases = HEADER_ALIASES[field.key] || [field.key]
    const matched = normalized.find(item => aliases.includes(item.norm))
    mapping[field.key] = matched ? matched.raw : ''
  }
  return mapping
}

/**
 * 按字段映射将 CSV 数据行转为导入请求 items 数组。
 * @param {string[]} headers
 * @param {string[][]} rows
 * @param {Record<string, string>} mapping
 * @returns {Array<Record<string, unknown>>}
 */
export function buildItemsFromCsv(headers, rows, mapping) {
  const headerIndex = new Map()
  headers.forEach((header, idx) => {
    if (!headerIndex.has(header)) headerIndex.set(header, idx)
  })

  const cellOf = (cols, fieldKey) => {
    const header = mapping?.[fieldKey]
    if (!header) return ''
    const idx = headerIndex.get(header)
    if (idx === undefined) return ''
    return (cols[idx] ?? '').trim()
  }

  return rows.map(cols => {
    const itemKey = cellOf(cols, 'item_key')
    const query = cellOf(cols, 'query')
    const goldAnswer = cellOf(cols, 'gold_answer')
    const evidenceText = cellOf(cols, 'evidence_text')
    const documentId = cellOf(cols, 'document_id')
    const chunkId = cellOf(cols, 'chunk_id')
    const pageNumberRaw = cellOf(cols, 'page_number')
    const category = cellOf(cols, 'category')
    const difficulty = cellOf(cols, 'difficulty')
    const split = cellOf(cols, 'split') || 'test'

    const goldEvidence = []
    if (evidenceText) {
      const evidence = { evidence_text: evidenceText }
      if (documentId) evidence.document_id = documentId
      if (chunkId) evidence.chunk_id = chunkId
      if (pageNumberRaw) {
        const parsedPage = Number(pageNumberRaw)
        evidence.page_number = Number.isInteger(parsedPage) ? parsedPage : pageNumberRaw
      }
      goldEvidence.push(evidence)
    }

    return {
      item_key: itemKey,
      query,
      gold_answer: goldAnswer || null,
      gold_evidence: goldEvidence,
      category: category || null,
      difficulty: difficulty || null,
      split,
    }
  })
}
