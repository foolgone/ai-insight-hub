import { Badge } from '../../../components/Badge'

export const SOURCE_META = {
  mixed: { label: '混合', variant: 'info' },
  doc: { label: '文档', variant: 'default' },
  conv: { label: '对话', variant: 'success' },
}

export const VERSION_STATUS_META = {
  draft: { label: '草稿', variant: 'warning' },
  published: { label: '已发布', variant: 'success' },
  archived: { label: '已归档', variant: 'default' },
}

export const SPLIT_LABELS = {
  train: 'train',
  valid: 'valid',
  test: 'test',
}

export function sourceBadge(sourceType) {
  const meta = SOURCE_META[sourceType] || { label: sourceType, variant: 'default' }
  return <Badge variant={meta.variant}>{meta.label}</Badge>
}

export function versionBadge(status) {
  const meta = VERSION_STATUS_META[status] || { label: status, variant: 'default' }
  return <Badge variant={meta.variant}>{meta.label}</Badge>
}

export function percent(value) {
  const number = Number(value) || 0
  return `${Math.round(number * 1000) / 10}%`
}
