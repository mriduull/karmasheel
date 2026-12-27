export const LANGUAGES = ['en', 'ne'] as const
export type Language = (typeof LANGUAGES)[number]
export const DEFAULT_LANGUAGE: Language = 'en'

/** Separate from the refresh token, so logging in or out never changes it. */
const LANGUAGE_KEY = 'workforce-match.language'

export function toLanguage(value: unknown): Language {
  return LANGUAGES.find((language) => language === value) ?? DEFAULT_LANGUAGE
}

/** The saved choice, or English. The browser's own language is never used.
 * Blocked storage (some private windows) only means the choice is not kept. */
export const languageStorage = {
  get(): Language {
    try {
      return toLanguage(localStorage.getItem(LANGUAGE_KEY))
    } catch {
      return DEFAULT_LANGUAGE
    }
  },
  set(language: Language): void {
    try {
      localStorage.setItem(LANGUAGE_KEY, language)
    } catch {
      // The page still changes language; it just starts in English next time.
    }
  },
}

/**
 * `lang` for text that is data, not interface copy: taxonomy names, job
 * titles, addresses. It is shown as written in either interface language, so
 * screen readers need its own language to pronounce it.
 */
export function textLanguage(text: string): Language {
  return /\p{Script=Devanagari}/u.test(text) ? 'ne' : 'en'
}
