import { apiFetch } from '@/api/client'
import type { ApiList } from '@/types/api'
import type {
  EmployerJobPost,
  JobCreatePayload,
  JobUpdatePayload,
  PublicJobPost,
  RoadBrowse,
  RoadSearch,
  WorkerCandidate,
} from '@/types/job'

export interface JobBrowseFilters {
  category?: number
  subcategory?: number
  workType?: string
}

/** The filters of the ordinary list. A place is never put in a URL. */
export function buildJobBrowseSearchParams(filters: JobBrowseFilters): URLSearchParams {
  const params = new URLSearchParams()

  if (filters.category !== undefined) params.set('category', String(filters.category))
  if (filters.subcategory !== undefined) params.set('subcategory', String(filters.subcategory))
  if (filters.workType) params.set('work_type', filters.workType)

  return params
}

/**
 * GET /api/jobs/browse/ — public, bare array (never a paginated envelope), never
 * filtered by distance.
 *
 * Deliberately called with `isPublic: true`: while road matching is off, the backend
 * filters the list of a signed-in worker by straight line and their travel radius,
 * without saying so. The jobs are the same for everybody.
 */
export function browseJobs(filters: JobBrowseFilters = {}): Promise<ApiList<PublicJobPost>> {
  const query = buildJobBrowseSearchParams(filters).toString()
  return apiFetch<ApiList<PublicJobPost>>(`/jobs/browse/${query ? `?${query}` : ''}`, { isPublic: true })
}

/** The backend cannot give road distances now, and a straight line must not take their place. */
export class RoadDistancesOff extends Error {}

/**
 * GET /api/jobs/browse/?max_distance_km= — by road from the saved location of the
 * signed-in worker, with their saved consent and way of travelling. While road
 * matching is off, the same request is answered with a list that is filtered by
 * straight line. That list is refused here, so that no page can show it.
 */
export async function browseJobsFromHome(maxDistanceKm: number, filters: JobBrowseFilters): Promise<RoadBrowse> {
  const params = buildJobBrowseSearchParams(filters)
  params.set('max_distance_km', String(maxDistanceKm))
  const answer = await apiFetch<RoadBrowse | ApiList<PublicJobPost>>(`/jobs/browse/?${params}`)
  if (Array.isArray(answer)) throw new RoadDistancesOff()
  return answer
}

/**
 * POST /api/jobs/browse/road/ — by road from a place that is entered for this one
 * search. The place is in the body, because URLs are logged. Call it only when the
 * person presses the button beside `road_browse_notice`: that is their permission,
 * and the backend cannot check it.
 */
export function browseJobsFromPlace(search: RoadSearch, filters: JobBrowseFilters): Promise<RoadBrowse> {
  return apiFetch<RoadBrowse>('/jobs/browse/road/', {
    method: 'POST',
    body: {
      ...search,
      category: filters.category,
      subcategory: filters.subcategory,
      work_type: filters.workType,
    },
  })
}

/**
 * GET /api/jobs/<id>/ — public for an active job (404 for a non-owner on a
 * closed/missing job). Returns `PublicJobPostSerializer`'s shape for any
 * non-owner viewer. Not called with `isPublic: true`, so the owning employer
 * can also open their closed job here; they receive `EmployerJobPost`, which
 * has every `PublicJobPost` field.
 */
export function fetchJobDetail(id: number | string): Promise<PublicJobPost> {
  return apiFetch<PublicJobPost>(`/jobs/${id}/`)
}

/** GET /api/jobs/ — the authenticated Employer's own jobs, bare array,
 * newest first (`JobPost.Meta.ordering = ["-created_at"]`). Any Employer
 * may list their own postings regardless of verification status
 * (`jobs/views.py:JobPostListCreateView` — only `POST` requires
 * `IsVerifiedEmployer`). Not paginated. */
export function fetchMyJobs(): Promise<ApiList<EmployerJobPost>> {
  return apiFetch<ApiList<EmployerJobPost>>('/jobs/')
}

/** POST /api/jobs/ — verified-Employer-only
 * (`jobs/permissions.py:IsVerifiedEmployer`, enforced server-side; the
 * frontend also gates the route with `RequireVerifiedEmployer` so this
 * 403 is a defensive fallback, not the primary gate). A new job always
 * starts `ACTIVE` — there is no draft status to request. */
export function createJob(payload: JobCreatePayload): Promise<EmployerJobPost> {
  return apiFetch<EmployerJobPost>('/jobs/', { method: 'POST', body: payload })
}

/**
 * GET /api/jobs/<id>/ for the OWNING employer — returns
 * `JobPostSerializer`'s full shape (`jobs/views.py:JobPostDetailView.get`,
 * `is_owner` branch), distinct from the public `fetchJobDetail` above.
 * 403 for a non-owner Employer, 404 if the job doesn't exist at all.
 */
export function fetchOwnerJob(id: number | string): Promise<EmployerJobPost> {
  return apiFetch<EmployerJobPost>(`/jobs/${id}/`)
}

/**
 * PATCH /api/jobs/<id>/ — owner-only, any verification status (editing an
 * existing job never requires `IsVerifiedEmployer`; only creating a new
 * one does — confirmed directly against `JobPostListCreateView.get_permissions`
 * vs. `JobPostDetailView`, which has no such check at all). Always
 * partial — the safest supported update behavior, matching every other
 * PATCH-based form in this app.
 */
export function updateJob(id: number | string, payload: JobUpdatePayload): Promise<EmployerJobPost> {
  return apiFetch<EmployerJobPost>(`/jobs/${id}/`, { method: 'PATCH', body: payload })
}

/**
 * GET /api/jobs/<id>/candidates/ — for the verified employer who owns the job
 * (`jobs/views.py:JobCandidatesView`). An unscored list by subcategory and
 * availability, never by distance — deliberately distinct from
 * `fetchJobWorkerRecommendations` in src/api/endpoints/recommendations.ts,
 * which is ranked and explained.
 */
export function fetchJobCandidates(jobId: number | string): Promise<ApiList<WorkerCandidate>> {
  return apiFetch<ApiList<WorkerCandidate>>(`/jobs/${jobId}/candidates/`)
}
