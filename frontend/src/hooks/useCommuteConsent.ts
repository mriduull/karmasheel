import { useQuery } from '@tanstack/react-query'
import { fetchCommuteConsent } from '@/api/endpoints/profiles'

export const COMMUTE_CONSENT_QUERY_KEY = ['profiles', 'worker', 'me', 'commute-consent'] as const

export function useCommuteConsent() {
  return useQuery({ queryKey: COMMUTE_CONSENT_QUERY_KEY, queryFn: fetchCommuteConsent })
}
