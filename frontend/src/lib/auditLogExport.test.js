import { describe, expect, it, vi } from 'vitest'
import * as downloadLib from './download'
import { buildAuditLogsCsv, buildAuditLogsJson, triggerAuditLogsExport } from './auditLogExport'

const SAMPLE = [
  {
    id: 1,
    event_id: 'evt-1',
    created_at: '2026-12-01T10:00:00Z',
    action: '=data.delete',
    resource_type: 'datasource',
    resource_id: 'ds-1',
    user_id: 'u-1',
    tenant_id: 't-1',
    ip_address: '127.0.0.1',
    before: { name: 'old' },
    after: null,
    details: { force: false },
  },
]

describe('auditLogExport', () => {
  it('builds structured JSON payload', () => {
    const payload = buildAuditLogsJson(SAMPLE, { action: 'data.delete' })
    expect(payload.schema_version).toBe('audit_logs.export.v1')
    expect(payload.total).toBe(1)
    expect(payload.filters).toEqual({ action: 'data.delete' })
  })

  it('builds UTF-8 BOM CSV with formula injection protection', () => {
    const csv = buildAuditLogsCsv(SAMPLE)
    expect(csv.startsWith('\uFEFF')).toBe(true)
    expect(csv).toContain('"\'=data.delete"')
  })

  it('triggers JSON and CSV browser downloads', () => {
    const spy = vi.spyOn(downloadLib, 'downloadTextFile').mockImplementation(() => {})
    const f1 = triggerAuditLogsExport({ items: SAMPLE, format: 'json' })
    const f2 = triggerAuditLogsExport({ items: SAMPLE, format: 'csv' })
    expect(f1.endsWith('.json')).toBe(true)
    expect(f2.endsWith('.csv')).toBe(true)
    expect(spy).toHaveBeenCalledTimes(2)
    spy.mockRestore()
  })
})
