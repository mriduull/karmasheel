import { useTranslation } from 'react-i18next'
import { textLanguage } from '@/i18n/language'
interface UnmatchedTermNoticeProps {
  terms: string[]
}

/**
 * Surfaces `unmatched_terms` from the last save response — phrases the
 * skill-normalization service couldn't confidently match, stored for
 * admin review rather than silently dropped
 * (`taxonomy/services.py:normalize_skill_phrases`). Never hidden.
 */
export function UnmatchedTermNotice({ terms }: UnmatchedTermNoticeProps) {
  const { t } = useTranslation()
  if (terms.length === 0) return null

  return (
    <div role="status" className="rounded-md bg-warning-bg p-3 text-warning-text">
      <p className="text-sm font-semibold">
        {t('skills.unmatched.title', { count: terms.length })}
      </p>
      <ul className="mt-1 list-inside list-disc text-sm">
        {terms.map((term) => (
          <li key={term} lang={textLanguage(term)}>
            {term}
          </li>
        ))}
      </ul>
      <p className="mt-1 text-sm">{t('skills.unmatched.body')}</p>
    </div>
  )
}

/** Phrases the person chose to send for review, shown only once the save has succeeded. */
export function SubmittedReviewNotice({ terms }: UnmatchedTermNoticeProps) {
  const { t } = useTranslation()
  if (terms.length === 0) return null

  return (
    <div role="status" className="rounded-md bg-success-bg p-3 text-success-text">
      <p className="text-sm font-semibold">{t('skills.submitted.title')}</p>
      <ul className="mt-1 list-inside list-disc text-sm">
        {terms.map((term) => (
          <li key={term} lang={textLanguage(term)}>
            {term}
          </li>
        ))}
      </ul>
      <p className="mt-1 text-sm">{t('skills.submitted.body', { count: terms.length })}</p>
    </div>
  )
}
