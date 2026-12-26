import type { TFunction } from 'i18next'
import { englishT } from '@/i18n'
import { translateMessage } from '@/i18n/messages'
import type { ApiErrorKind, ApiErrorShape } from '@/types/api'

/**
 * Normalized shape for every failure `apiFetch` can produce — the two DRF
 * error bodies (`{"detail": "..."}` and field-keyed arrays), a network
 * failure (no response at all), and everything else collapsed to `server`.
 */
export class ApiError extends Error implements ApiErrorShape {
  kind: ApiErrorKind
  status: number | null
  detail: string | null
  fieldErrors: Record<string, string[]> | null

  constructor(shape: ApiErrorShape) {
    super(shape.detail ?? `Request failed${shape.status ? ` (${shape.status})` : ''}`)
    this.name = 'ApiError'
    this.kind = shape.kind
    this.status = shape.status
    this.detail = shape.detail
    this.fieldErrors = shape.fieldErrors
  }
}

/**
 * Thrown whenever `fetch()` itself rejects — no HTTP response was ever
 * received. This covers two genuinely different situations that a raw
 * `TypeError: Failed to fetch` cannot distinguish on its own:
 *   - the browser has no network connectivity at all (`navigator.onLine
 *     === false`) — kind 'network', "you're offline";
 *   - the browser IS online but the request couldn't be completed —
 *     connection refused (backend not running), DNS failure, timeout, or
 *     a CORS-blocked response (e.g. the frontend's origin isn't in the
 *     backend's `CORS_ALLOWED_ORIGINS`) — kind 'unreachable', "can't
 *     reach the server". Telling a fully-online user they're "offline"
 *     when the real problem is a stopped/misconfigured backend is
 *     actively misleading, so these must never share one message.
 */
export function networkError(): ApiError {
  const isOffline = typeof navigator !== 'undefined' && navigator.onLine === false
  const kind: ApiErrorKind = isOffline ? 'network' : 'unreachable'
  return new ApiError({ kind, status: null, detail: null, fieldErrors: null })
}

function splitErrorBody(body: unknown): {
  detail: string | null
  fieldErrors: Record<string, string[]> | null
} {
  if (!body || typeof body !== 'object') {
    return { detail: null, fieldErrors: null }
  }

  const record = body as Record<string, unknown>

  if (typeof record.detail === 'string') {
    return { detail: record.detail, fieldErrors: null }
  }

  const fieldErrors: Record<string, string[]> = {}
  let hasFieldErrors = false

  for (const [key, value] of Object.entries(record)) {
    if (Array.isArray(value) && value.every((item) => typeof item === 'string')) {
      fieldErrors[key] = value as string[]
      hasFieldErrors = true
    }
  }

  return { detail: null, fieldErrors: hasFieldErrors ? fieldErrors : null }
}

export async function parseErrorResponse(response: Response): Promise<ApiError> {
  let body: unknown = null

  try {
    body = await response.clone().json()
  } catch {
    body = null
  }

  const { detail, fieldErrors } = splitErrorBody(body)

  let kind: ApiErrorKind
  if (response.status === 401) kind = 'unauthorized'
  else if (response.status === 403) kind = 'forbidden'
  else if (response.status === 400) kind = 'validation'
  else kind = 'server'

  return new ApiError({ kind, status: response.status, detail, fieldErrors })
}

/**
 * Banner text for a failed request. Backend `detail` text is shown wherever it
 * exists; the rest covers what the backend can't describe itself.
 *
 * Translated screens keep the error in state and pass their own `t` while
 * rendering, so an open banner follows the language. Without `t` the text is
 * English, for screens that are not translated yet.
 */
export function toBannerMessage(error: ApiError, t: TFunction = englishT): string {
  switch (error.kind) {
    case 'network':
      return t('errors.offline')
    case 'unreachable':
      return t('errors.unreachable')
  }

  if (error.detail) return translateMessage(t, error.detail)

  switch (error.kind) {
    case 'unauthorized':
      return t('errors.sessionEnded')
    case 'forbidden':
      return t('errors.forbidden')
    case 'validation':
      return t('errors.invalidForm')
    default:
      return t('errors.generic')
  }
}

/** Banner text for anything a request can throw, not only an `ApiError`. */
export function failureMessage(error: unknown, t: TFunction): string {
  return error instanceof ApiError ? toBannerMessage(error, t) : t('errors.generic')
}

/** Flattens `fieldErrors` to one message per field, for `setError` in a
 * form. Django's `validate_password` (used by registration) commonly
 * raises several messages at once (e.g. "too short" AND "too common") —
 * all of them are joined, not just the first, so nothing is silently
 * dropped. */
export function toFieldErrors(error: ApiError): Record<string, string> | null {
  if (!error.fieldErrors) return null

  const flat: Record<string, string> = {}
  for (const [field, messages] of Object.entries(error.fieldErrors)) {
    if (messages.length > 0) flat[field] = messages.join(' ')
  }
  return flat
}
