import type { TFunction } from 'i18next'
import {
  isMessageReference,
  joinFieldMessages,
  serverText,
  type MessageReference,
  type ServerMessage,
} from '@/i18n/messages'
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
  detailReference?: MessageReference
  fieldMessages: Record<string, ServerMessage[]> | null

  constructor(shape: ApiErrorShape) {
    super(shape.detail ?? `Request failed${shape.status ? ` (${shape.status})` : ''}`)
    this.name = 'ApiError'
    this.kind = shape.kind
    this.status = shape.status
    this.detail = shape.detail
    this.fieldErrors = shape.fieldErrors
    this.detailReference = shape.detailReference
    this.fieldMessages =
      shape.fieldMessages ??
      (shape.fieldErrors &&
        Object.fromEntries(
          Object.entries(shape.fieldErrors).map(([field, texts]) => [field, texts.map((text) => ({ text }))]),
        ))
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

/** Message codes by the path of their text in the body (docs/API_MESSAGES.md). */
function readReferences(localization: unknown): Map<string, MessageReference> {
  const references = new Map<string, MessageReference>()
  if (!Array.isArray(localization)) return references
  for (const entry of localization) {
    if (isMessageReference(entry)) {
      const { code, params } = entry
      references.set(JSON.stringify((entry as { path?: unknown }).path), { code, params })
    }
  }
  return references
}

/** Every text below `node`. Errors of a list are nested by position, and a few
 * endpoints send a text without a list around it. */
function collectMessages(
  node: unknown,
  path: (string | number)[],
  references: Map<string, MessageReference>,
): ServerMessage[] {
  if (typeof node === 'string') {
    return [{ text: node, reference: references.get(JSON.stringify(path)) }]
  }
  if (Array.isArray(node)) {
    return node.flatMap((item, index) => collectMessages(item, [...path, index], references))
  }
  if (node && typeof node === 'object') {
    return Object.entries(node).flatMap(([key, value]) => collectMessages(value, [...path, key], references))
  }
  return []
}

function splitErrorBody(
  body: unknown,
): Pick<ApiErrorShape, 'detail' | 'fieldErrors' | 'detailReference' | 'fieldMessages'> {
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    return { detail: null, fieldErrors: null }
  }

  const { localization, ...record } = body as Record<string, unknown>
  const references = readReferences(localization)

  if (typeof record.detail === 'string') {
    return {
      detail: record.detail,
      detailReference: references.get(JSON.stringify(['detail'])),
      fieldErrors: null,
    }
  }

  const fieldErrors: Record<string, string[]> = {}
  const fieldMessages: Record<string, ServerMessage[]> = {}
  for (const [field, value] of Object.entries(record)) {
    const messages = collectMessages(value, [field], references)
    if (messages.length === 0) continue
    // Several items of a list can have the same problem. Say it once.
    fieldMessages[field] = messages.filter(
      ({ text }, index) => messages.findIndex((other) => other.text === text) === index,
    )
    fieldErrors[field] = fieldMessages[field].map(({ text }) => text)
  }

  return Object.keys(fieldErrors).length > 0
    ? { detail: null, fieldErrors, fieldMessages }
    : { detail: null, fieldErrors: null }
}

export async function parseErrorResponse(response: Response): Promise<ApiError> {
  let body: unknown = null

  try {
    body = await response.clone().json()
  } catch {
    body = null
  }

  const messages = splitErrorBody(body)

  let kind: ApiErrorKind
  if (response.status === 401) kind = 'unauthorized'
  else if (response.status === 403) kind = 'forbidden'
  else if (response.status === 400) kind = 'validation'
  else kind = 'server'

  return new ApiError({ kind, status: response.status, ...messages })
}

/**
 * Banner text for a failed request. Backend `detail` text is shown wherever it
 * exists; the rest covers what the backend can't describe itself.
 *
 * Keep the error, not this text, in state and call this while rendering, so an
 * open banner follows the language.
 */
export function toBannerMessage(error: ApiError, t: TFunction): string {
  switch (error.kind) {
    case 'network':
      return t('errors.offline')
    case 'unreachable':
      return t('errors.unreachable')
  }

  if (error.detail) return serverText(t, error.detail, error.detailReference)

  switch (error.kind) {
    case 'unauthorized':
      return t('errors.sessionEnded')
    case 'forbidden':
      return t('errors.forbidden')
    case 'validation': {
      // Screens that can show errors on their fields use toFieldErrors() first.
      const messages = Object.values(error.fieldMessages ?? {}).flat()
      const texts = messages.map(({ text, reference }) => serverText(t, text, reference))
      return texts.length > 0 ? [...new Set(texts)].join(' ') : t('errors.invalidForm')
    }
    default:
      return t('errors.generic')
  }
}

/** Banner text for anything a request can throw, not only an `ApiError`. */
export function failureMessage(error: unknown, t: TFunction): string {
  return error instanceof ApiError ? toBannerMessage(error, t) : t('errors.generic')
}

/** The messages of one field as text, or null if it has none. */
export function fieldMessage(error: ApiError, field: string, t: TFunction): string | null {
  const messages = error.fieldMessages?.[field]
  return messages?.length
    ? messages.map(({ text, reference }) => serverText(t, text, reference)).join(' ')
    : null
}

/** One string per field, for `setError` in a form; show it with
 * `fieldErrorText`. A field often has several messages at once (a password can
 * be "too short" AND "too common") — all of them are kept, not just the first,
 * so nothing is silently dropped. */
export function toFieldErrors(error: ApiError): Record<string, string> | null {
  if (!error.fieldMessages) return null

  const flat: Record<string, string> = {}
  for (const [field, messages] of Object.entries(error.fieldMessages)) {
    if (messages.length > 0) flat[field] = joinFieldMessages(messages)
  }
  return flat
}
