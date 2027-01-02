import { useQuery, type QueryClient } from '@tanstack/react-query'
import { fetchCommuteConsent } from '@/api/endpoints/profiles'
import { WORKER_PROFILE_QUERY_KEY } from './useWorkerProfile'

export const COMMUTE_CONSENT_QUERY_KEY = ['profiles', 'worker', 'me', 'commute-consent'] as const

export function useCommuteConsent() {
  return useQuery({ queryKey: COMMUTE_CONSENT_QUERY_KEY, queryFn: fetchCommuteConsent })
}

/** Which saved profile and which consent are loaded. The counts only go up, so going back
 * to an earlier place is a change too. */
export const consentBasis = (queryClient: QueryClient) => ({
  profile: queryClient.getQueryState(WORKER_PROFILE_QUERY_KEY)?.dataUpdateCount,
  consent: queryClient.getQueryState(COMMUTE_CONSENT_QUERY_KEY)?.dataUpdateCount,
})

/** Whether the answer to an agreement or a withdrawal may be older than what has been
 * loaded, or is being loaded, since it was sent. */
export function isSuperseded(queryClient: QueryClient, sentWith: ReturnType<typeof consentBasis>) {
  const now = consentBasis(queryClient)
  const state = queryClient.getQueryState(COMMUTE_CONSENT_QUERY_KEY)
  return (
    now.profile !== sentWith.profile ||
    now.consent !== sentWith.consent ||
    !state ||
    state.isInvalidated ||
    state.fetchStatus !== 'idle'
  )
}
