import type { MessageReference } from '@/i18n/messages'

/** profiles/models.py:WorkerProfile.TransportPreference */
export const TRANSPORT_MODES = ['walk', 'bicycle', 'motorcycle', 'drive', 'transit'] as const
export type TransportMode = (typeof TRANSPORT_MODES)[number]
export type TransportPreference = TransportMode | 'unspecified'

/** recommendations/commute_scoring.py:CommuteState. The API may add others, so the
 * field itself is a plain string. */
export type CommuteState =
  | 'verified'
  | 'no_route'
  | 'imprecise'
  | 'snap_unknown'
  | 'too_far'
  | 'no_consent'
  | 'no_location'
  | 'mode_unspecified'
  | 'mode_unsupported'
  | 'budget_exhausted'
  | 'temporarily_unavailable'
  | 'not_checked'
  | 'not_calculated'
  | 'visitor_limit'

/**
 * recommendations/serializers.py:CommuteViewSerializer. Only for the person who asks,
 * never for an employer. Everything but `state` and `mode` is null unless
 * `state` is `verified`.
 */
export interface Commute {
  state: string
  mode: string
  confidence: string | null
  radius: string | null
  distance_km: number | null
  duration_minutes: number | null
}

/** What every answer with road distances says about how much was looked up. */
export interface RoadCoverage {
  /** complete, limited, interrupted or without_commute */
  ranking: string
  not_checked: number
  /** Measured and too far away. Not part of recommendations. */
  outside_radius?: number
  retry_after_seconds?: number | null
}

/** Two groups that must never be mixed or sorted together. */
export interface RoadAnswer<Row extends { commute: Commute }> extends RoadCoverage {
  verified: Row[]
  not_verified: Row[]
}

/** GET, POST and DELETE /api/profiles/worker/me/commute-consent/ */
export interface CommuteConsent {
  granted: boolean
  granted_policy_version: number | null
  granted_at: string | null
  withdrawn_at: string | null
  current_policy_version: number
  notice: string
  notice_code: MessageReference | null
}

/** What an employer sees. `not_confirmed` never means that the worker cannot come. */
export type EmployerCommute = 'confirmed' | 'not_confirmed'

export interface Workplace {
  employer: number
  address: string
  latitude: string
  longitude: string
}

/** GET and POST /api/jobs/<id>/commute-confirmation/, the worker's own view. */
export interface CommuteConfirmation {
  job: number
  job_title: string
  employer_name: string | null
  commute: EmployerCommute
  confirmed_at: string | null
  workplace_changed: boolean
  can_confirm: boolean
  workplace: Workplace | null
  message: string
  message_code: MessageReference | null
  notice: string
  notice_code: MessageReference | null
}
