import { useTranslation } from 'react-i18next'
import { setLanguage } from '@/i18n'
import type { Language } from '@/i18n/language'

/** Each name is in its own language, so it can be read whichever language the
 * page is in. The accessible name keeps the visible letters, for voice control. */
const OPTIONS: { language: Language; code: string; name: string }[] = [
  { language: 'ne', code: 'NP', name: 'नेपाली' },
  { language: 'en', code: 'EN', name: 'English' },
]

export function LanguageSwitch() {
  const { t, i18n } = useTranslation()

  return (
    <div
      role="group"
      aria-label={t('language.label')}
      className="flex shrink-0 items-center divide-x divide-text-secondary/30"
    >
      {OPTIONS.map(({ language, code, name }) => {
        const isCurrent = i18n.language === language

        return (
          <button
            key={language}
            type="button"
            lang={language}
            aria-label={`${code} – ${name}`}
            aria-pressed={isCurrent}
            title={name}
            onClick={() => setLanguage(language)}
            className={`min-h-touch min-w-touch text-sm hover:bg-surface-muted ${
              isCurrent
                ? 'font-bold text-brand-primary underline underline-offset-4'
                : 'font-semibold text-text-secondary'
            }`}
          >
            {code}
          </button>
        )
      })}
    </div>
  )
}
