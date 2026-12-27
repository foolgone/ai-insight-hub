import { downloadTextFile, toCsv } from './download'

export function buildAuditLogsJson(items, filters = {}) {
  return {
    schema_version: 'audit_logs.export.v1',
    exported_at: new Date().toISOString(),
    filters,
    total: items.length,
    items,
  }
}

export function buildAuditLogsCsv(items) {
  const header = [
    'id',
    'event_id',
    'created_at',
    'action',
    'resource_type',
    'resource_id',
    'user_id',
    'ip_address',
    'before',
    'after',
    'details',
  ]
  const rows = items.map(row => [
    row.id ?? '',
    row.event_id || '',
    row.created_at || '',
    row.action || '',
    row.resource_type || '',
    row.resource_id || '',
    row.user_id || '',
    row.ip_address || '',
    row.before ? JSON.stringify(row.before) : '',
    row.after ? JSON.stringify(row.after) : '',
    row.details ? JSON.stringify(row.details) : '',
  ])
  return toCsv([header, ...rows])
}

export function triggerAuditLogsExport({ items, filters = {}, format }) {
  const stamp = new Date().toISOString().slice(0, 10)
  const filename = `audit-logs_${stamp}.${format}`
  if (format === 'json') {
    const payload = buildAuditLogsJson(items, filters)
    downloadTextFile(filename, JSON.stringify(payload, null, 2), 'application/json;charset=utf-8')
    return filename
  }
  downloadTextFile(filename, buildAuditLogsCsv(items), 'text/csv;charset=utf-8')
  return filename
}
