import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import * as copilotApi from '../api/copilot'
import { notify } from '../lib/toast'

export const copilotKeys = {
  all: ['copilot'],
  config: () => ['copilot', 'config'],
  session: (scopeType, scopeId, compareRunId = '') => [
    'copilot',
    'session',
    scopeType,
    scopeId,
    compareRunId || '',
  ],
}

export function useCopilotConfigQuery({ enabled = true } = {}) {
  return useQuery({
    queryKey: copilotKeys.config(),
    queryFn: copilotApi.getCopilotConfig,
    enabled,
    staleTime: 60_000,
  })
}

export function useUpdateCopilotConfig() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: copilotApi.updateCopilotConfig,
    onSuccess: data => {
      queryClient.setQueryData(copilotKeys.config(), data)
      queryClient.invalidateQueries({ queryKey: copilotKeys.all })
      notify.success('AI 助手配置已保存')
    },
  })
}

export function useCopilotSessionQuery(scopeType, scopeId, { compareRunId, enabled = true } = {}) {
  return useQuery({
    queryKey: copilotKeys.session(scopeType, scopeId, compareRunId),
    queryFn: () => copilotApi.getCopilotSession(scopeType, scopeId, { compareRunId }),
    enabled: Boolean(enabled && scopeType && scopeId),
    staleTime: 10_000,
  })
}

export function useClearCopilotSession(scopeType, scopeId) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => copilotApi.clearCopilotSession(scopeType, scopeId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: copilotKeys.all })
      notify.success('对话记录已清空')
    },
  })
}
