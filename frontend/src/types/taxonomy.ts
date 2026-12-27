import type { SkillMatchMethod, SkillMatchSuggestion } from './skill'

/** taxonomy/serializers.py:CategorySerializer — GET /api/taxonomy/categories/ */
export interface Category {
  id: number
  name: string
  /** Display names only (`i18n/taxonomy.ts`); empty if not translated. */
  name_ne?: string
}

/** taxonomy/serializers.py:SubcategorySerializer — GET /api/taxonomy/subcategories/?category= */
export interface Subcategory {
  id: number
  name: string
  name_ne?: string
  category: number
}

/** taxonomy/serializers.py:SkillTagTreeSerializer — nested only, inside CategoryTree. */
export interface SkillTagTree {
  id: number
  name: string
  name_ne?: string
}

/** taxonomy/serializers.py:SkillTagSerializer — GET /api/taxonomy/skills/ */
export interface SkillSearchResult extends SkillTagTree {
  subcategory: number
}

/** taxonomy/serializers.py:SubcategoryTreeSerializer */
export interface SubcategoryTree {
  id: number
  name: string
  name_ne?: string
  skills: SkillTagTree[]
}

/** taxonomy/serializers.py:CategoryTreeSerializer — GET /api/taxonomy/tree/
 * returns a bare array of these (ListAPIView), not a single object. */
export interface CategoryTree {
  id: number
  name: string
  name_ne?: string
  subcategories: SubcategoryTree[]
}

export interface JobTaxonomyInferenceRequest {
  title: string
  description: string
  required_skills: string[]
  preferred_skills: string[]
}

export interface JobTaxonomyMatchedTerm {
  term: string
  source: 'required_skill' | 'preferred_skill' | 'job_text'
  skill_id: number
  skill_name: string
  skill_name_ne?: string
  subcategory: number
  subcategory_name: string
  subcategory_name_ne?: string
  category: number
  category_name: string
  category_name_ne?: string
  confidence: number
  method: SkillMatchMethod
  suggestions: SkillMatchSuggestion[]
  is_confident_match: boolean
}

export interface JobTaxonomyInferenceResult {
  category: number | null
  category_name: string | null
  category_name_ne?: string | null
  subcategory: number | null
  subcategory_name: string | null
  subcategory_name_ne?: string | null
  matched_terms: JobTaxonomyMatchedTerm[]
  suggested_terms: JobTaxonomyMatchedTerm[]
  confidence: number
}

export type OccupationalRequirement = 'claimed' | 'required' | 'preferred' | 'unspecified'

export interface OccupationalTextAnalysisResult {
  language: 'en' | 'ne' | 'ne-romanized' | 'mixed' | 'unknown'
  provider_used: boolean
  provider_error: string | null
  local_skill_suggestions: Array<{
    id: number
    name: string
    name_ne?: string
    category: string
    category_ne?: string
    subcategory: string
    subcategory_ne?: string
    input_phrase: string
    requirement?: OccupationalRequirement
    evidence?: 'explicit' | 'inferred'
  }>
  /** Similar local skills that are not equivalent; never assignable from here. */
  local_skill_review_suggestions?: Array<{
    id: number
    name: string
    name_ne?: string
    category: string
    category_ne?: string
    subcategory: string
    subcategory_ne?: string
    input_phrase: string
    relation: 'broader' | 'narrower' | 'related'
    requirement: OccupationalRequirement
    evidence: 'explicit' | 'inferred'
    confirmation_eligible: false
    exact_requirement_eligible: false
    mapping_status: 'non_equivalent_review_only'
    /** Why it was held back. When set, `relation` is only a placeholder. */
    review_reason?: string
  }>
  esco_skill_suggestions: Array<{
    concept_uri: string
    preferred_label: string
    input_phrase: string
    relation: string
    requirement: OccupationalRequirement
    evidence: 'explicit' | 'inferred'
    confirmation_eligible: boolean
    exact_requirement_eligible: false
    mapping_status: 'equivalent_pending_confirmation' | 'non_equivalent_review_only'
    review_reason?: string
  }>
  occupation_suggestions: Array<{
    phrase: string
    normalized_english: string
    explicit: boolean
    assertion_type?: string
    verified_identity?: false
    concept: { concept_uri: string; preferred_label: string; relation?: string } | null
  }>
  unresolved_terms: string[]
  negated_skills: Array<{ phrase: string; normalized_english: string }>
  contextual_skills?: Array<{
    phrase: string
    normalized_english: string
    assertion_type: string
    assignment_eligible: boolean
    reason?: string | null
    negation_type?: string
    unresolved_qualifiers?: string[]
    source_evidence: string
    source_evidence_literal: boolean
  }>
  occupation_evidence?: Array<{
    phrase: string
    normalized_english: string
    assertion_type: string
    suggestion_eligible: boolean
    verified_identity: false
    source_evidence: string
  }>
  validated_experience?: Array<Record<string, unknown>>
  validated_qualifications?: Array<Record<string, unknown>>
  /** `not_needed`, `complete` or `incomplete`. */
  contradiction_check?: string
  semantic_retrieval?: 'disabled' | 'not_needed' | 'used' | 'unavailable'
  requires_confirmation: boolean
}
