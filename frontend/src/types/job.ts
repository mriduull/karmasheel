import type { EmployerVerificationStatus } from '@/hooks/useEmployerVerificationStatus'
import type { SkillTagSummary } from './skill'
import type { SkillMatch } from './profile'
import type { Commute, RoadAnswer, TransportMode } from './commute'

export type JobStatus = 'ACTIVE' | 'CLOSED'
export type WorkType = 'FULL_TIME' | 'PART_TIME' | 'CONTRACT' | 'ONE_TIME'
export type WageType = 'HOURLY' | 'DAILY' | 'MONTHLY' | 'FIXED'

export type { SkillTagSummary }

/**
 * jobs/serializers.py:PublicJobPostSerializer — the read-only, public-safe
 * shape returned by `GET /api/jobs/browse/` and `GET /api/jobs/<id>/` for
 * anonymous/non-owner requests. Deliberately has NO distance field (a search by
 * road distance sends it beside the job, see `RoadBrowse`) and no employer contact
 * details or PAN/VAT.
 */
export interface PublicJobPost {
  id: number
  title: string
  description: string
  category: number
  category_name: string
  category_name_ne?: string
  subcategory: number
  subcategory_name: string
  subcategory_name_ne?: string
  employer_name: string
  employer_verification_status: EmployerVerificationStatus
  required_skills: SkillTagSummary[]
  preferred_skills: SkillTagSummary[]
  address: string
  latitude: string
  longitude: string
  required_experience_years: number
  wage_type: WageType
  wage_amount: string
  work_type: WorkType
  scheduled_datetime: string | null
  duration_days: number | null
  number_of_workers_required: number
  application_deadline: string | null
  status: JobStatus
  created_at: string
  updated_at: string
}

/**
 * jobs/serializers.py:JobPostSerializer — the OWNER-view shape, returned
 * from `GET /api/jobs/` (own list), `POST /api/jobs/` (create),
 * `GET/PUT/PATCH /api/jobs/<id>/` when the requester owns the job. It has
 * every `PublicJobPost` field, because the public job page also renders it
 * for the owner, plus the skill-matching fields below. Those are only
 * meaningfully non-empty in a create/update response — see
 * `types/profile.ts:WorkerProfile.unmatched_terms` for the identical
 * pattern. `required_skills_input`/`preferred_skills_input` are write-only
 * and never appear in a response body.
 */
export interface EmployerJobPost extends PublicJobPost {
  unmatched_required_terms: string[]
  unmatched_preferred_terms: string[]
  required_skill_matches: SkillMatch[]
  preferred_skill_matches: SkillMatch[]
}

/**
 * `POST /api/jobs/` request body. `required_skills_input`/
 * `preferred_skills_input` are free-text phrase lists, resolved
 * server-side (`taxonomy/services.py:normalize_skill_phrases`) — never
 * validated as "real" skills client-side. `status` is deliberately never
 * sent — a new job always starts `ACTIVE`
 * (`JobPost.status` default), there is no draft state.
 */
export interface JobCreatePayload {
  title: string
  category: number
  subcategory: number
  description: string
  address: string
  latitude: number
  longitude: number
  required_experience_years: number
  wage_type: WageType
  wage_amount: number
  work_type: WorkType
  scheduled_datetime?: string | null
  duration_days?: number | null
  number_of_workers_required: number
  application_deadline?: string | null
  required_skills_input?: string[]
  preferred_skills_input?: string[]
  required_skills_review_input?: string[]
  preferred_skills_review_input?: string[]
}

/**
 * `PATCH /api/jobs/<id>/` request body — a true partial update
 * (`JobPostSerializer` via `DjangoModelSerializer`'s standard partial
 * mechanics, same as `WorkerProfileSerializer`): every field optional,
 * omitted fields left untouched. `status` is only ever sent here as
 * `'CLOSED'` (closing a job) — the serializer's own `validate_status`
 * rejects `'CLOSED' -> 'ACTIVE'`, so this type intentionally does not
 * offer `'ACTIVE'` as a settable value on an existing job.
 */
/**
 * jobs/serializers.py:WorkerCandidateSerializer — GET /api/jobs/<id>/candidates/,
 * the coarse, unscored candidate list. Deliberately has no phone number,
 * address or coordinates, and no score/ranking field at all — never synthesize one client-side; this
 * endpoint is a pre-filter, not a ranking (see RecommendedWorkerSummary in
 * types/recommendation.ts for the scored equivalent).
 */
export interface WorkerCandidate {
  id: number
  username: string
  display_name?: string
  experience_years: number
  is_available: boolean
  expected_wage: string | null
  skills: SkillTagSummary[]
}

/** jobs/serializers.py:RoadBrowseRequestSerializer, POST /api/jobs/browse/road/ */
export interface RoadSearch {
  latitude: number
  longitude: number
  mode: TransportMode
  /** At most 30. */
  max_distance_km: number
}

/** recommendations/serializers.py:RoadBrowseSerializer */
export type RoadBrowse = RoadAnswer<{ job: PublicJobPost; commute: Commute }>

export interface JobUpdatePayload {
  title?: string
  category?: number
  subcategory?: number
  description?: string
  address?: string
  latitude?: number
  longitude?: number
  required_experience_years?: number
  wage_type?: WageType
  wage_amount?: number
  work_type?: WorkType
  scheduled_datetime?: string | null
  duration_days?: number | null
  number_of_workers_required?: number
  application_deadline?: string | null
  required_skills_input?: string[]
  preferred_skills_input?: string[]
  required_skills_review_input?: string[]
  preferred_skills_review_input?: string[]
  status?: 'CLOSED'
}
