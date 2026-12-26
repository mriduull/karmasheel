import type { ReactNode } from 'react'
import { I18nextProvider } from 'react-i18next'
import { englishI18n } from '.'

/**
 * Marks a screen whose own text is not translated yet. Everything inside,
 * including shared components that already have Nepali text, stays in English,
 * so nobody sees half-translated screens, and `lang` tells screen readers so.
 *
 * To translate a screen: move its text into the catalogs, then remove this
 * wrapper from its route (src/routes/router.tsx) or layout.
 */
export function UntranslatedContent({ children }: { children: ReactNode }) {
  return (
    <I18nextProvider i18n={englishI18n}>
      <div lang="en" className="contents">
        {children}
      </div>
    </I18nextProvider>
  )
}
