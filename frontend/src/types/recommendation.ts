import type { MessageReference } from '@/i18n/messages'
import type { Commute, EmployerCommute, RoadAnswer } from './commute'
import type { SkillTagSummary } from './skill'
import type { JobStatus, WageType, WorkType } from './job'
import type { EmployerVerificationStatus } from '@/hooks/useEmployerVerificationStatus'

/**
 * recommendations/serializers.py:SkillScoreSerializer — 70% required-skill
 * coverage + 30% cosine similarity (weights configurable server-side, not
 * shown to the user as a formula).
 */
export interface SkillScore {
  skill_score: number
  required_skill_coverage: number
  cosine_similarity_score: number
  matched_required_skills: SkillTagSummary[]
  missing_required_skills: SkillTagSummary[]
  matched_preferred_skills: SkillTagSummary[]
}

export interface AvailabilitySubScores {
  is_available: boolean
  wage_compatibility_score: number
  travel_radius_compatibility_score: number
}

/**
 * recommendations/services.py: the dict shape differs by `evaluate_match`
 * direction — `worker_to_job` scores the JOB's employer reliability
 * (includes `verification_status`), `job_to_worker` scores the WORKER's own
 * reliability (no `verification_status` — workers aren't verified).
 * `verification_status` is therefore optional here, not invented as always
 * present.
 */
export interface ReliabilitySubScores {
  contact_verified: boolean
  profile_completeness: number
  verification_status?: EmployerVerificationStatus
}

/** What every recommendation explains, whatever its format. `reciprocal_preference_score`
 * is explanatory only ("Mutual fit") — never rendered as a second ranking number. */
export interface MatchExplanation {
  skill: SkillScore
  reciprocal_preference_score: number
  reasons: string[]
  warnings: string[]
  /** The code of each sentence above, in the same order. */
  reason_codes?: (MessageReference | null)[]
  warning_codes?: (MessageReference | null)[]
}

/**
 * recommendations/serializers.py:_BaseRecommendationSerializer: a job for a worker while
 * `ROAD_MATCHING_ENABLED` is off. Its distance is a straight line, never a road.
 */
export interface RecommendationResultBase extends MatchExplanation {
  final_score: number
  distance_km: number | null
  distance_score: number | null
  experience_score: number
  availability_preference_score: number
  availability_sub_scores: AvailabilitySubScores
  reliability_verification_score: number
  reliability_sub_scores: ReliabilitySubScores
  employer_side_suitability: number
  worker_side_suitability: number
}

/** recommendations/serializers.py:RecommendedJobSerializer — the public-safe
 * job summary nested inside a worker-to-job recommendation / near-miss job. */
export interface RecommendedJobSummary {
  id: number
  title: string
  category_name: string
  category_name_ne?: string
  subcategory_name: string
  subcategory_name_ne?: string
  employer_name: string
  address: string
  required_experience_years: number
  wage_type: WageType
  wage_amount: string
  work_type: WorkType
  status: JobStatus
}

/** recommendations/serializers.py:RecommendedWorkerSerializer — no phone
 * number, address, coordinates or other private contact detail; never add
 * a "contact this worker" affordance from this shape. */
export interface RecommendedWorkerSummary {
  id: number
  username: string
  display_name?: string
  experience_years: number
  is_available: boolean
  expected_wage: string | null
  skills: SkillTagSummary[]
}

/** GET /api/recommendations/jobs/ and each entry of `near_miss_jobs` from
 * GET /api/recommendations/opportunities/ — identical shape
 * (`NearMissJobSerializer` reuses `JobRecommendationSerializer`'s fields). */
export interface JobRecommendation extends RecommendationResultBase {
  job: RecommendedJobSummary
}

/**
 * recommendations/serializers.py:RoadJobRecommendationSerializer, while
 * `ROAD_MATCHING_ENABLED` is on. A score that needs a distance is null, not 0, if the
 * distance is not known; `score_without_commute` is always there.
 */
export interface RoadJobRecommendation extends MatchExplanation {
  job: RecommendedJobSummary
  commute: Commute
  score_basis: 'with_commute' | 'without_commute'
  final_score: number | null
  score_without_commute: number
  /** The lowest and highest that the final score can be. */
  score_range: number[]
  experience_score: number
  wage_compatibility_score: number
  distance_score: number | null
  travel_radius_compatibility_score: number | null
  availability_preference_score: number | null
  reliability_verification_score: number
  reliability_sub_scores: ReliabilitySubScores
  employer_side_suitability: number
  worker_side_suitability: number
  /** Only in the opportunity advisory. */
  score_certain?: boolean
}

export type RoadRecommendations = RoadAnswer<RoadJobRecommendation>

/** GET /api/recommendations/jobs/: the flag of the backend decides which one. */
export type JobRecommendations = JobRecommendation[] | RoadRecommendations

/**
 * GET /api/recommendations/jobs/<job_id>/workers/
 * (recommendations/serializers.py:CandidateRecommendationSerializer). Nothing here depends
 * on where the worker lives. `commute` is what the worker chose to say about this job.
 */
export interface WorkerRecommendation extends MatchExplanation {
  worker: RecommendedWorkerSummary
  non_commute_compatibility: number
  commute: EmployerCommute
  experience_score: number
  wage_compatibility_score: number
  reliability_verification_score: number
  reliability_sub_scores: ReliabilitySubScores
  employer_side_suitability: number
  worker_side_suitability: number
}

/** recommendations/advisory.py:MissingSkillAdvisory /
 * recommendations/serializers.py:MissingSkillAdvisorySerializer.
 * `missing_frequency` = how many near-miss jobs are missing this skill;
 * `required_frequency` = how many near-miss jobs require it at all (a
 * broader demand signal); `job_ids` lets the UI deep-link to the specific
 * jobs this skill would help unlock. */
export interface MissingSkillAdvisory {
  skill: SkillTagSummary
  missing_frequency: number
  required_frequency: number
  reason?: string
  reason_code?: MessageReference | null
  job_ids: number[]
  /** With road distances: how many of the jobs are in each group. */
  verified_count?: number
  not_verified_count?: number
}

/** GET /api/recommendations/opportunities/ */
export interface OpportunityAdvisory {
  near_miss_jobs: JobRecommendation[]
  missing_skills: MissingSkillAdvisory[]
}

/** The same with road distances. */
export interface RoadOpportunityAdvisory extends RoadAnswer<RoadJobRecommendation> {
  missing_skills: MissingSkillAdvisory[]
}
