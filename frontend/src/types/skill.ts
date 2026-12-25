/**
 * profiles/serializers.py:SkillTagSummarySerializer — reused verbatim by
 * both `WorkerProfileSerializer.skills` and
 * `PublicJobPostSerializer.required_skills`/`preferred_skills`. Note
 * `subcategory` is a plain string here (StringRelatedField), unlike the
 * taxonomy app's own SkillTag shape where `subcategory` is a numeric id.
 */
export interface SkillTagSummary {
  id: number
  name: string
  /** Present in current API responses; optional for older cached responses. */
  category?: string
  subcategory: string
}

export type SkillMatchMethod =
  | 'exact_name'
  | 'exact_alias'
  | 'exact_action_phrase'
  | 'token_match'
  | 'fuzzy'
  | 'unmatched'

export interface SkillMatchSuggestion extends SkillTagSummary {
  confidence: number
}
