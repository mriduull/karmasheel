import { apiFetch } from '@/api/client'
import type { ApiList } from '@/types/api'
import type {
  Category,
  CategoryTree,
  JobTaxonomyInferenceRequest,
  JobTaxonomyInferenceResult,
  OccupationalTextAnalysisResult,
  SkillSearchResult,
  Subcategory,
} from '@/types/taxonomy'

/** GET /api/taxonomy/categories/ — public, bare array, alphabetical. */
export function fetchCategories(): Promise<ApiList<Category>> {
  return apiFetch<ApiList<Category>>('/taxonomy/categories/')
}

export function analyzeOccupationalText(
  text: string,
  context: 'worker' | 'job',
): Promise<OccupationalTextAnalysisResult> {
  return apiFetch<OccupationalTextAnalysisResult>('/taxonomy/analyze-occupational-text/', {
    method: 'POST',
    body: { text, context, privacy_confirmed: true },
  })
}

/** GET /api/readiness/ — public. `semantic` is `loading` until similar-skill search has started. */
export function fetchReadiness(): Promise<{ status: string; semantic?: string }> {
  return apiFetch<{ status: string; semantic?: string }>('/readiness/', { isPublic: true })
}

/** GET /api/taxonomy/subcategories/?category=<id> — public, bare array.
 * `categoryId` omitted fetches every subcategory unscoped. */
export function fetchSubcategories(categoryId?: number): Promise<ApiList<Subcategory>> {
  const query = categoryId !== undefined ? `?category=${categoryId}` : ''
  return apiFetch<ApiList<Subcategory>>(`/taxonomy/subcategories/${query}`)
}

/** GET /api/taxonomy/tree/ — public, bare array of category trees
 * (categories -> subcategories -> active skills), not a single object. */
export function fetchTaxonomyTree(): Promise<ApiList<CategoryTree>> {
  return apiFetch<ApiList<CategoryTree>>('/taxonomy/tree/')
}

/** GET /api/taxonomy/skills/?search= — public, bare array. Finds names and aliases in English,
 * Romanized Nepali and Nepali, and Nepali display names. */
export function searchSkills(search: string, signal?: AbortSignal): Promise<ApiList<SkillSearchResult>> {
  return apiFetch<ApiList<SkillSearchResult>>(`/taxonomy/skills/?search=${encodeURIComponent(search)}`, { signal })
}

export function inferJobTaxonomy(
  payload: JobTaxonomyInferenceRequest,
  signal?: AbortSignal,
): Promise<JobTaxonomyInferenceResult> {
  return apiFetch<JobTaxonomyInferenceResult>('/taxonomy/infer-job-category/', {
    method: 'POST',
    body: payload,
    signal,
  })
}
