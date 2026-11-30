import { downloadTextFile, toCsv } from './download'

const FORMULA_PREFIX = /^[=+\-@\t\r]/

function safeCsvCell(value) {
  const str = String(value ?? '')
  return FORMULA_PREFIX.test(str) ? `'${str}` : str
}

function sanitizeFilenamePart(raw) {
  return String(raw || 'dataset')
    .trim()
    .replace(/[^\w\u4e00-\u9fa5-]+/g, '_')
    .slice(0, 48)
}

export function buildQaDatasetExportFilename(datasetName, versionNumber, ext) {
  const safeName = sanitizeFilenamePart(datasetName)
  const ver = versionNumber ? `v${versionNumber}` : 'v1'
  return `${safeName}_${ver}.${ext}`
}

export function buildQaDatasetJsonPayload({ dataset, version, items }) {
  return {
    schema_version: 'qa_dataset.export.v1',
    exported_at: new Date().toISOString(),
    dataset: {
      id: dataset?.id || null,
      name: dataset?.name || '',
      source_type: dataset?.source_type || 'mixed',
      description: dataset?.description || null,
    },
    version: {
      id: version?.id || null,
      version: version?.version ?? null,
      status: version?.status || 'draft',
      checksum: version?.checksum || null,
      item_count: items.length,
    },
    items: items.map(item => ({
      item_key: item.item_key,
      query: item.query,
      gold_answer: item.gold_answer,
      gold_evidence: Array.isArray(item.gold_evidence) ? item.gold_evidence : [],
      category: item.category ?? null,
      difficulty: item.difficulty ?? null,
      source: item.source ?? null,
      split: item.split || 'test',
      metadata: item.metadata || {},
    })),
  }
}

export function buildQaDatasetCsv(items) {
  const header = [
    'item_key',
    'query',
    'gold_answer',
    'category',
    'difficulty',
    'source',
    'split',
    'gold_evidence',
  ]
  const rows = items.map(item => [
    safeCsvCell(item.item_key),
    safeCsvCell(item.query),
    safeCsvCell(item.gold_answer),
    safeCsvCell(item.category || ''),
    safeCsvCell(item.difficulty || ''),
    safeCsvCell(item.source || ''),
    safeCsvCell(item.split || 'test'),
    safeCsvCell(
      Array.isArray(item.gold_evidence) && item.gold_evidence.length
        ? JSON.stringify(item.gold_evidence)
        : ''
    ),
  ])
  return toCsv([header, ...rows])
}

export function triggerQaDatasetExport({ dataset, version, items, format }) {
  const filename = buildQaDatasetExportFilename(dataset?.name, version?.version, format)
  if (format === 'json') {
    const payload = buildQaDatasetJsonPayload({ dataset, version, items })
    downloadTextFile(filename, JSON.stringify(payload, null, 2), 'application/json;charset=utf-8')
    return filename
  }
  const csv = buildQaDatasetCsv(items)
  downloadTextFile(filename, csv, 'text/csv;charset=utf-8')
  return filename
}
