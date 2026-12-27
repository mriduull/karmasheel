import { textLanguage } from '@/i18n/language'

/** Text people or the taxonomy supplied, shown as written in either interface
 * language. `lang` lets screen readers pronounce it correctly. */
export function StoredText({ children }: { children: string }) {
  return <span lang={textLanguage(children)}>{children}</span>
}
