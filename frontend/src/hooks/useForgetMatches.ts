import { useCallback } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { OPPORTUNITY_ADVISORY_QUERY_KEY } from './useOpportunityAdvisory'
import { WORKER_JOB_RECOMMENDATIONS_QUERY_KEY } from './useWorkerJobRecommendations'

/** Drops matches that were worked out with an earlier place, way of travelling, radius
 * or consent. They must not be shown again, not even while new ones load. */
export function useForgetMatches() {
  const queryClient = useQueryClient()
  return useCallback(() => {
    queryClient.removeQueries({ queryKey: WORKER_JOB_RECOMMENDATIONS_QUERY_KEY, exact: true })
    queryClient.removeQueries({ queryKey: OPPORTUNITY_ADVISORY_QUERY_KEY, exact: true })
  }, [queryClient])
}
