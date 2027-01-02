import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  confirmCommute,
  fetchCommuteConfirmation,
  fetchCommuteConfirmations,
  withdrawCommuteConfirmation,
} from '@/api/endpoints/applications'
import type { Workplace } from '@/types/commute'

const CONFIRMATIONS_QUERY_KEY = ['commute-confirmations'] as const
const confirmationQueryKey = (jobId: number) => [...CONFIRMATIONS_QUERY_KEY, jobId] as const

export function useCommuteConfirmation(jobId: number, options: { enabled: boolean }) {
  return useQuery({
    queryKey: confirmationQueryKey(jobId),
    queryFn: () => fetchCommuteConfirmation(jobId),
    enabled: options.enabled,
  })
}

export function useCommuteConfirmations() {
  return useQuery({ queryKey: [...CONFIRMATIONS_QUERY_KEY, 'all'], queryFn: fetchCommuteConfirmations })
}

/** Confirms a workplace, or withdraws with `null`. Whatever the answer, the page then
 * shows the state of the backend: after 409 the new workplace, which only the worker
 * can confirm. */
export function useChangeCommuteConfirmation(jobId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (workplace: Workplace | null): Promise<void> => {
      if (workplace) await confirmCommute(jobId, workplace)
      else await withdrawCommuteConfirmation(jobId)
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: CONFIRMATIONS_QUERY_KEY }),
  })
}
