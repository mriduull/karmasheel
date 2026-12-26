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

/**
 * The API answers in English only. Until it sends message codes, the fixed
 * sentences that login and registration can receive are recognised by their
 * exact text. Anything else is shown as received.
 */
const SERVER_MESSAGES = new Map<string, `server.${keyof typeof en.server}`>(
  Object.entries(en.server).map(([key, text]) => [text, `server.${key as keyof typeof en.server}`] as const),
)

export function translateMessage(t: TFunction, message: string): string {
  if (isValidationKey(message)) return t(message)
  const serverKey = SERVER_MESSAGES.get(message)
  return serverKey ? t(serverKey) : message
}

/** One field can have several server messages. They are kept apart, one per
 * line, so that each can be translated. */
export const joinFieldMessages = (messages: string[]) => messages.join('\n')

export function fieldErrorText(t: TFunction, message: string | undefined): string | undefined {
  return message
    ?.split('\n')
    .map((line) => translateMessage(t, line))
    .join(' ')
}
