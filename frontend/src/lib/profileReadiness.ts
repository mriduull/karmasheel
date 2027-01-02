import type { WorkerProfile } from '@/types/profile'

/** Items are keys of `profile.readiness.item` in the catalogs. */
export interface ProfileReadiness {
  isReady: boolean
  missingRequired: Array<'address' | 'skill'>
  suggestions: Array<'location' | 'wage'>
}

/**
 * Frontend-only heuristic — the backend has no "completeness score" or
 * readiness field anywhere in `WorkerProfileSerializer`. A profile is
 * considered ready to show employers once it has an address and at
 * least one standardized skill; location and expected wage are called
 * out as optional improvements, never as blockers.
 */
export function computeProfileReadiness(profile: WorkerProfile): ProfileReadiness {
  const missingRequired: ProfileReadiness['missingRequired'] = []
  const suggestions: ProfileReadiness['suggestions'] = []

  if (!profile.address.trim()) missingRequired.push('address')
  if (profile.skills.length === 0) missingRequired.push('skill')

  if (profile.latitude === null || profile.longitude === null) {
    suggestions.push('location')
  }
  if (profile.expected_wage === null) {
    suggestions.push('wage')
  }

  return { isReady: missingRequired.length === 0, missingRequired, suggestions }
}
