import { useQuery } from '@tanstack/react-query'
import { listAuditLogs } from '../api/auditLogs'

export const auditLogKeys = {
  all: ['audit-logs'],
  list: params => ['audit-logs', 'list', params],
}

export function useAuditLogsQuery(params = {}, options = {}) {
  return useQuery({
    queryKey: auditLogKeys.list(params),
    queryFn: () => listAuditLogs(params),
    staleTime: 15_000,
    ...options,
  })
}
