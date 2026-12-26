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
  /** Display names only (`i18n/taxonomy.ts`); empty if not translated. */
  name_ne?: string
  /** Present in current API responses; optional for older cached responses. */
  category?: string
  category_ne?: string
  subcategory: string
  subcategory_ne?: string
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
