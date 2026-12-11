import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import * as targetApi from '../api/ragTargets'

export const ragTargetKeys = {
  all: ['rag-targets'],
  presets: ['rag-targets', 'presets'],
  list: (params = {}) => ['rag-targets', 'list', params],
  detail: targetId => ['rag-targets', 'detail', targetId],
}

export function useRagTargetPresetsQuery(options = {}) {
  return useQuery({
    queryKey: ragTargetKeys.presets,
    queryFn: () => targetApi.listRagTargetPresets(),
    staleTime: 5 * 60 * 1000,
    ...options,
  })
}

export function useRagTargetsQuery(params = {}, options = {}) {
  return useQuery({
    queryKey: ragTargetKeys.list(params),
    queryFn: () => targetApi.listRagTargets(params),
    ...options,
  })
}

export function useRagTargetQuery(targetId, options = {}) {
  return useQuery({
    queryKey: ragTargetKeys.detail(targetId),
    queryFn: () => targetApi.getRagTarget(targetId),
    enabled: Boolean(targetId),
    ...options,
  })
}

export function useCreateRagTarget() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: payload => targetApi.createRagTarget(payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ragTargetKeys.all }),
  })
}

export function useUpdateRagTarget() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ targetId, payload }) => targetApi.updateRagTarget(targetId, payload),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: ragTargetKeys.all })
      if (variables?.targetId) {
        queryClient.invalidateQueries({ queryKey: ragTargetKeys.detail(variables.targetId) })
      }
    },
  })
}

export function useDeleteRagTarget() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: targetId => targetApi.deleteRagTarget(targetId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ragTargetKeys.all }),
  })
}

export function useTestRagTargetDraft() {
  return useMutation({
    mutationFn: payload => targetApi.testRagTargetDraft(payload),
  })
}

export function useTestRagTarget() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ targetId, payload }) => targetApi.testRagTarget(targetId, payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ragTargetKeys.all }),
  })
}
