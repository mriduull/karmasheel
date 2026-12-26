import type { Translation } from '../../types'
import type * as en from '../en/format'

export const format: Translation<typeof en.format> = {
  currency: 'रु. {{amount}}',
  wage: {
    HOURLY: '{{amount}} / घण्टा',
    DAILY: '{{amount}} / दिन',
    MONTHLY: '{{amount}} / महिना',
    FIXED: '{{amount}} (एकमुष्ट)',
  },
  wageType: {
    HOURLY: 'घण्टाको',
    DAILY: 'दिनको',
    MONTHLY: 'महिनाको',
    FIXED: 'एकमुष्ट',
  },
  workType: {
    FULL_TIME: 'फुल टाइम',
    PART_TIME: 'पार्ट टाइम',
    CONTRACT: 'करार',
    ONE_TIME: 'एक पटकको काम',
  },
  postedToday: 'आज राखिएको',
  postedDaysAgo_one: '{{count}} दिन अघि राखिएको',
  postedDaysAgo_other: '{{count}} दिन अघि राखिएको',
  date: '{{year}} {{month}} {{day}}',
  dateTime: '{{date}}, {{time}}',
  month: {
    jan: 'जनवरी',
    feb: 'फेब्रुअरी',
    mar: 'मार्च',
    apr: 'अप्रिल',
    may: 'मे',
    jun: 'जुन',
    jul: 'जुलाई',
    aug: 'अगस्ट',
    sep: 'सेप्टेम्बर',
    oct: 'अक्टोबर',
    nov: 'नोभेम्बर',
    dec: 'डिसेम्बर',
  },
}
