import { downloadTextFile, toCsv } from './download'

const FORMULA_PREFIX = /^[=+\-@\t\r]/

function safeCell(value) {
  const str = String(value ?? '')
  return FORMULA_PREFIX.test(str) ? `'${str}` : str
}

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
    'tenant_id',
    'ip_address',
    'before',
    'after',
    'details',
  ]
  const rows = items.map(row => [
    safeCell(row.id),
    safeCell(row.event_id || ''),
    safeCell(row.created_at || ''),
    safeCell(row.action || ''),
    safeCell(row.resource_type || ''),
    safeCell(row.resource_id || ''),
    safeCell(row.user_id || ''),
    safeCell(row.tenant_id || ''),
    safeCell(row.ip_address || ''),
    safeCell(row.before ? JSON.stringify(row.before) : ''),
    safeCell(row.after ? JSON.stringify(row.after) : ''),
    safeCell(row.details ? JSON.stringify(row.details) : ''),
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
