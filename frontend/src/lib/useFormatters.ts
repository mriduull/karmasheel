import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { toLanguage } from '@/i18n/language'
import type { WageType, WorkType } from '@/types/job'
import {
  formatCurrency,
  formatDate,
  formatDateTime,
  formatNumber,
  formatPostedRelativeTime,
  formatWage,
  formatWageTypeLabel,
  formatWorkType,
} from './formatters'

/** The formatters in the language of the surrounding screen. Components that
 * use this re-render when the language changes. */
export function useFormatters() {
  const { i18n } = useTranslation()
  const language = toLanguage(i18n.language)

  return useMemo(
    () => ({
      number: (value: number, options?: Intl.NumberFormatOptions) =>
        formatNumber(value, language, options),
      currency: (value: string) => formatCurrency(value, language),
      wage: (wageType: WageType, amount: string) => formatWage(wageType, amount, language),
      wageType: (wageType: WageType) => formatWageTypeLabel(wageType, language),
      workType: (workType: WorkType) => formatWorkType(workType, language),
      date: (isoString: string) => formatDate(isoString, language),
      dateTime: (isoString: string) => formatDateTime(isoString, language),
      postedRelativeTime: (isoString: string) =>
        formatPostedRelativeTime(isoString, new Date(), language),
    }),
    [language],
  )
}
