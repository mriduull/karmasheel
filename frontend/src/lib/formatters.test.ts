import { describe, expect, it } from 'vitest'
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

describe('formatPostedRelativeTime', () => {
  const now = new Date('2026-08-24T12:00:00Z')

  it('reports jobs posted earlier today as "today"', () => {
    expect(formatPostedRelativeTime('2026-08-24T06:00:00Z', now, 'en')).toBe('Posted today')
  })

  it('uses singular phrasing for exactly one day ago', () => {
    expect(formatPostedRelativeTime('2026-08-23T12:00:00Z', now, 'en')).toBe('Posted 1 day ago')
  })

  it('uses plural phrasing for multiple days ago', () => {
    expect(formatPostedRelativeTime('2026-08-19T12:00:00Z', now, 'en')).toBe('Posted 5 days ago')
  })
})

describe('formatting in English and Nepali', () => {
  // Built from local parts, so the expected text does not depend on the time zone.
  const afternoon = new Date(2026, 11, 26, 15, 45).toISOString()

  it('formats wages with the unit of each language', () => {
    expect(formatWage('DAILY', '1300.00', 'en')).toBe('Rs. 1,300 / day')
    expect(formatWage('FIXED', '1300.50', 'en')).toBe('Rs. 1,300.5 (fixed)')
    expect(formatWage('DAILY', '1300.00', 'ne')).toBe('रु. १,३०० / दिन')
    expect(formatWage('FIXED', '1300.50', 'ne')).toBe('रु. १,३००.५ (एकमुष्ट)')
  })

  it('groups large amounts the way each language does, with localized digits', () => {
    expect(formatNumber(1234567.5, 'en')).toBe('1,234,567.5')
    expect(formatNumber(1234567.5, 'ne')).toBe('१२,३४,५६७.५')
    expect(formatCurrency('150000.00', 'ne')).toBe('रु. १,५०,०००')
  })

  it('shows an amount it cannot read as received', () => {
    expect(formatCurrency('unknown', 'en')).toBe('Rs. unknown')
  })

  it('keeps Gregorian dates and localizes the month', () => {
    expect(formatDate(afternoon, 'en')).toBe('Dec 26, 2026')
    expect(formatDate(afternoon, 'ne')).toBe('२०२६ डिसेम्बर २६')
    expect(formatDateTime(afternoon, 'ne')).toBe('२०२६ डिसेम्बर २६, १५:४५')
  })

  it('leaves English dates exactly as they were before localization', () => {
    for (let month = 0; month < 12; month += 1) {
      const isoString = new Date(2026, month, 5, 9, 7).toISOString()
      expect(formatDateTime(isoString, 'en')).toBe(
        new Date(isoString).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' }),
      )
    }
  })

  it('names fixed choices', () => {
    expect(formatWorkType('FULL_TIME', 'en')).toBe('Full-time')
    expect(formatWorkType('FULL_TIME', 'ne')).toBe('फुल टाइम')
    expect(formatWageTypeLabel('MONTHLY', 'ne')).toBe('महिनाको')
  })

  it('tells how long ago a job was posted', () => {
    const now = new Date('2026-08-24T12:00:00Z')
    expect(formatPostedRelativeTime('2026-08-24T06:00:00Z', now, 'ne')).toBe('आज राखिएको')
    expect(formatPostedRelativeTime('2026-08-19T12:00:00Z', now, 'ne')).toBe('५ दिन अघि राखिएको')
  })
})
