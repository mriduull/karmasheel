import type { en } from './locales/en'

/** The shape every other language must have: the same keys, any text. A missing
 * or extra key is a compile error. */
export type Translation<T> = {
  readonly [Key in keyof T]: T[Key] extends string ? string : Translation<T[Key]>
}

declare module 'i18next' {
  interface CustomTypeOptions {
    defaultNS: 'translation'
    resources: { translation: typeof en }
  }
}
