import i18next from '@/i18n'
import { DEFAULT_LANGUAGE, type Language } from '@/i18n/language'
import type { WageType, WorkType } from '@/types/job'

/**
 * Every formatter takes the interface language last and defaults to English.
 * Translated components get them already bound from `useFormatters()`; screens
 * that are not translated yet call them directly and stay in English.
 *
 * Both languages use 0-9 digits and the Gregorian calendar. Only the wording,
 * order and digit grouping differ, never the value.
 */

/** Nepali groups digits as 12,34,567. `en-IN` does that with 0-9 digits, and
 * every browser has it, unlike Nepali locale data. */
const NUMBER_LOCALE: Record<Language, string> = { en: 'en-US', ne: 'en-IN' }
const TIME_LOCALE: Record<Language, string> = { en: 'en-US', ne: 'en-GB' }

export function formatNumber(
  value: number,
  language: Language = DEFAULT_LANGUAGE,
  options?: Intl.NumberFormatOptions,
): string {
  return value.toLocaleString(NUMBER_LOCALE[language], options)
}

/** Amounts arrive as DRF DecimalField strings (e.g. "1300.00"). */
export function formatCurrency(value: string, language: Language = DEFAULT_LANGUAGE): string {
  const amount = Number(value)
  return i18next.getFixedT(language)('format.currency', {
    amount: Number.isFinite(amount)
      ? formatNumber(amount, language, { minimumFractionDigits: 0, maximumFractionDigits: 2 })
      : value,
  })
}

export function formatWage(
  wageType: WageType,
  wageAmount: string,
  language: Language = DEFAULT_LANGUAGE,
): string {
  return i18next.getFixedT(language)(`format.wage.${wageType}`, {
    amount: formatCurrency(wageAmount, language),
  })
}

export function formatWorkType(workType: WorkType, language: Language = DEFAULT_LANGUAGE): string {
  return i18next.getFixedT(language)(`format.workType.${workType}`)
}

export function formatWageTypeLabel(
  wageType: WageType,
  language: Language = DEFAULT_LANGUAGE,
): string {
  return i18next.getFixedT(language)(`format.wageType.${wageType}`)
}

const MONTHS = [
  'jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec',
] as const

function dateText(date: Date, language: Language): string {
  const t = i18next.getFixedT(language)
  return t('format.date', {
    year: date.getFullYear(),
    month: t(`format.month.${MONTHS[date.getMonth()]}`),
    day: date.getDate(),
  })
}

/** Dates arrive as ISO 8601 strings and are shown in the browser's time zone. */
export function formatDate(isoString: string, language: Language = DEFAULT_LANGUAGE): string {
  return dateText(new Date(isoString), language)
}

export function formatDateTime(isoString: string, language: Language = DEFAULT_LANGUAGE): string {
  const date = new Date(isoString)
  return i18next.getFixedT(language)('format.dateTime', {
    date: dateText(date, language),
    time: date.toLocaleTimeString(TIME_LOCALE[language], { timeStyle: 'short' }),
  })
}

/** Converts a backend ISO 8601 string to the `YYYY-MM-DDTHH:mm` value an
 * `<input type="datetime-local">` expects, in the browser's local time
 * (datetime-local has no timezone concept of its own — this is the
 * standard, unavoidable interpretation). */
export function toDatetimeLocalInputValue(isoString: string): string {
  const date = new Date(isoString)
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** Converts a `datetime-local` input value (interpreted as local time, by
 * the same convention as `toDatetimeLocalInputValue`) back to an ISO 8601
 * string for the backend. */
export function fromDatetimeLocalInputValue(value: string): string {
  return new Date(value).toISOString()
}

/**
 * Coarse, human-readable relative time (e.g. "Posted today", "Posted 3
 * days ago") from a real `created_at` ISO 8601 timestamp — used on the
 * landing page's job preview cards. Never estimates or invents a value;
 * `null`/malformed input is the caller's problem to avoid, not this
 * function's to guess around.
 */
export function formatPostedRelativeTime(
  isoString: string,
  now: Date = new Date(),
  language: Language = DEFAULT_LANGUAGE,
): string {
  const created = new Date(isoString)
  const diffMs = now.getTime() - created.getTime()
  const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24))

  const t = i18next.getFixedT(language)
  return diffDays <= 0 ? t('format.postedToday') : t('format.postedDaysAgo', { count: diffDays })
}
