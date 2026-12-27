import type { Language } from '@/i18n/language'
import { apiFetch, apiFetchRaw } from '@/api/client'
import type { WorkerProfile, WorkerProfileUpdatePayload } from '@/types/profile'
import type { CommuteConsent } from '@/types/commute'
import type { LocationValue } from '@/types/location'
import type { EmployerProfile, EmployerProfileUpdatePayload } from '@/types/employer'

/** GET /api/profiles/worker/me/ — 404s if no profile exists yet
 * (structurally shouldn't happen: accounts/serializers.py:RegisterSerializer
 * auto-creates an empty WorkerProfile for every WORKER registration). */
export function fetchWorkerProfile(): Promise<WorkerProfile> {
  return apiFetch<WorkerProfile>('/profiles/worker/me/')
}

/**
 * PATCH /api/profiles/worker/me/ — a true partial update
 * (`WorkerProfileSerializer.update`): any field omitted from `payload` is
 * left completely untouched server-side. `skill_input` replaces the
 * confirmed skill set only when present; `skill_review_input` can submit
 * disputed phrases without changing that set when used on its own.
 */
export function updateWorkerProfile(payload: WorkerProfileUpdatePayload): Promise<WorkerProfile> {
  return apiFetch<WorkerProfile>('/profiles/worker/me/', { method: 'PATCH', body: payload })
}

const COMMUTE_CONSENT = '/profiles/worker/me/commute-consent/'

/** The worker's permission for road distances from their saved location. It says nothing
 * about searches from another place, and employers never see it. */
export function fetchCommuteConsent(): Promise<CommuteConsent> {
  return apiFetch<CommuteConsent>(COMMUTE_CONSENT)
}

/** `policyVersion` is that of the notice the worker has just read, and `reviewed` the saved
 * place they have checked, with the profile and the `location_revision` it was shown with. The
 * API refuses it if the place has been changed since, even if it was changed back, or if the
 * profile is another one. */
export function grantCommuteConsent(
  policyVersion: number,
  reviewed: LocationValue,
  shownWith: Pick<WorkerProfile, 'id' | 'location_revision'>,
): Promise<CommuteConsent> {
  const { address, latitude, longitude } = reviewed
  return apiFetch<CommuteConsent>(COMMUTE_CONSENT, {
    method: 'POST',
    body: {
      policy_version: policyVersion,
      reviewed_location: {
        address,
        latitude,
        longitude,
        profile_id: shownWith.id,
        location_revision: shownWith.location_revision,
      },
    },
  })
}

export function withdrawCommuteConsent(): Promise<CommuteConsent> {
  return apiFetch<CommuteConsent>(COMMUTE_CONSENT, { method: 'DELETE' })
}

export function updateWorkerProfilePhoto(file: File): Promise<WorkerProfile> {
  const formData = new FormData()
  formData.set('profile_photo', file, file.name)
  return apiFetch<WorkerProfile>('/profiles/worker/me/', { method: 'PATCH', body: formData })
}

/** GET /api/profiles/worker/me/cv/preview/ — an HTML document
 * (`Content-Type: text/html`), generated entirely from the worker's own
 * stored profile data (profiles/views.py:WorkerCVPreviewView). `apiFetch`
 * already falls through to `.text()` for any non-JSON/PDF content type, so
 * this returns the raw HTML string, meant to be rendered in a sandboxed
 * iframe (`src/components/shared/CVPreviewFrame.tsx`), never via
 * `dangerouslySetInnerHTML`. */
export function fetchWorkerCvPreviewHtml(language: Language): Promise<string> {
  return apiFetch<string>(`/profiles/worker/me/cv/preview/?language=${language}`)
}

export interface WorkerCvPdfResult {
  blob: Blob
  filename: string
}

/** GET /api/profiles/worker/me/cv/pdf/ — binary PDF with the real filename
 * in `Content-Disposition` (profiles/views.py:WorkerCVPdfView). Uses
 * `apiFetchRaw` directly (not `apiFetch`) because the filename lives in a
 * response header that `apiFetch`'s parsed return value discards — this is
 * still the same authenticated client, with the same one-refresh-and-retry
 * behavior on a 401, not a separate fetch path. Callers own creating and
 * revoking the object URL for the returned blob (see WorkerCV.tsx). */
export async function fetchWorkerCvPdf(language: Language): Promise<WorkerCvPdfResult> {
  const response = await apiFetchRaw(`/profiles/worker/me/cv/pdf/?language=${language}`)
  const blob = await response.blob()

  const disposition = response.headers.get('content-disposition') ?? ''
  const match = /filename="?([^";]+)"?/i.exec(disposition)
  const filename = match?.[1] ?? 'cv.pdf'

  return { blob, filename }
}

/** GET /api/profiles/employer/me/ — 404s if no profile exists yet
 * (structurally shouldn't happen — registration auto-creates one for
 * every EMPLOYER, exactly like the Worker profile). */
export function fetchEmployerProfile(): Promise<EmployerProfile> {
  return apiFetch<EmployerProfile>('/profiles/employer/me/')
}

/** PATCH /api/profiles/employer/me/ — true partial update
 * (`EmployerProfileSerializer`). `verification_status` is read-only
 * server-side; this payload type has no field for it at all. */
export function updateEmployerProfile(
  payload: EmployerProfileUpdatePayload,
): Promise<EmployerProfile> {
  return apiFetch<EmployerProfile>('/profiles/employer/me/', { method: 'PATCH', body: payload })
}
