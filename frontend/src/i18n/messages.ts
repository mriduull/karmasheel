import type { TFunction } from 'i18next'
import { en } from './locales/en'

/**
 * A message kept in state: how to word it, not the finished text, so one that
 * is already open changes language with the page. It is an object because React
 * would call a plain function given to a state setter.
 */
export interface LocalizedText {
  text: (t: TFunction) => string
}

/** Form schemas use a key as their message, so an error already on screen
 * changes language with the page. */
export type ValidationKey = `validation.${keyof typeof en.validation}`

export const validationKey = (key: ValidationKey) => key

function isValidationKey(message: string): message is ValidationKey {
  return message.startsWith('validation.') && message.slice('validation.'.length) in en.validation
}

/** A message code from the API, sent beside the English text it stands for
 * (docs/API_MESSAGES.md). */
export interface MessageReference {
  code: string
  params: Record<string, unknown>
}

/** Checks data from the API, so that a surprise falls back to the English text. */
export function isMessageReference(value: unknown): value is MessageReference {
  if (!value || typeof value !== 'object') return false
  const { code, params } = value as Partial<MessageReference>
  return typeof code === 'string' && !!params && typeof params === 'object' && !Array.isArray(params)
}

type ServerKey = keyof typeof en.server

/** The catalog key of a code, or null for one this version does not know.
 * Codes about a number have a key per plural form; `t` picks it by `count`. */
function serverKey({ code, params }: MessageReference): ServerKey | null {
  const entry = Object.hasOwn(en.server, code) ? code : `${code}_other`
  if (!Object.hasOwn(en.server, entry)) return null
  if (entry !== code && typeof params.count !== 'number') return null
  const names = [...en.server[entry as ServerKey].matchAll(/\{\{(\w+)\}\}/g)].map(([, name]) => name)
  return names.every((name) => params[name] != null) ? (code as ServerKey) : null
}

/** One parameter as text. A skill arrives as `{ id, name }`; this is the place
 * to show another name for its id. */
function parameterText(t: TFunction, name: string, value: unknown): string {
  if (Array.isArray(value)) return value.map((item) => parameterText(t, name, item)).join(', ')
  if (value && typeof value === 'object') return String((value as { name?: unknown }).name ?? '')
  const text = String(value)
  if (name.endsWith('_status') && Object.hasOwn(en.serverStatus, text)) {
    return t(`serverStatus.${text as keyof typeof en.serverStatus}`)
  }
  return text
}

/** A message from the API in the current language, or its English text if it has
 * no code, or one that is unknown or incomplete. */
export function serverText(t: TFunction, text: string, reference?: MessageReference | null): string {
  const key = reference && serverKey(reference)
  if (!key) return text
  const values = Object.fromEntries(
    Object.entries(reference.params).map(([name, value]) => [
      name,
      name === 'count' ? value : parameterText(t, name, value),
    ]),
  )
  // The values were checked against the message above, which types cannot see.
  return t(`server.${key}` as 'server.match_distance', values as { distance_km: string })
}

/** Forms keep one string per field. A server message with a code is stored in it
 * as this mark and JSON, so that it can still change language. */
const REFERENCE_MARK = '\u0001'

export interface ServerMessage {
  text: string
  reference?: MessageReference
}

/** One field can have several server messages: one per line, so that each can be
 * translated. Read the result with `fieldErrorText`. */
export const joinFieldMessages = (messages: ServerMessage[]) =>
  messages
    .map((message) => (message.reference ? REFERENCE_MARK + JSON.stringify(message) : message.text))
    .join('\n')

function translateLine(t: TFunction, line: string): string {
  if (isValidationKey(line)) return t(line)
  if (!line.startsWith(REFERENCE_MARK)) return line
  const { text, reference } = JSON.parse(line.slice(REFERENCE_MARK.length)) as ServerMessage
  return serverText(t, text, reference)
}

export function fieldErrorText(t: TFunction, message: string | undefined): string | undefined {
  return message
    ?.split('\n')
    .map((line) => translateLine(t, line))
    .join(' ')
}
