import type { Translation } from '../../types'
import type * as en from '../en/ratings'

export const ratings: Translation<typeof en.ratings> = {
  title: 'तपाईंको रेटिङ',
  introWorker: 'काम सकिएपछि रोजगारदाताले तपाईंलाई दिएको रेटिङ।',
  introEmployer: 'काम सकिएपछि कामदारले तपाईंलाई दिएको रेटिङ।',
  whereWorker: 'सकिएको कामको रोजगारदातालाई <page>आवेदन</page> पेजबाट रेटिङ दिन सक्नुहुन्छ।',
  whereEmployer: 'सकिएको कामको कामदारलाई त्यही कामको “आवेदनहरू” पेजबाट रेटिङ दिन सक्नुहुन्छ।',
  emptyTitle: 'अहिलेसम्म रेटिङ आएको छैन',
  emptyBody: 'एउटा काम पूरा भएपछि रेटिङ आउन थाल्छ।',
  count_one: '{{count}} वटा रेटिङ',
  count_other: '{{count}} वटा रेटिङ',
  outOfFive: '५ मध्ये {{score}} तारा',
  rateEmployer: 'रोजगारदातालाई रेटिङ दिनुहोस्',
  rateWorker: 'कामदारलाई रेटिङ दिनुहोस्',
  score: 'कति तारा दिने',
  stars_one: '{{count}} तारा',
  stars_other: '{{count}} तारा',
  review: 'केही लेख्न चाहनुहुन्छ? (नलेखे पनि हुन्छ)',
  submit: 'रेटिङ पठाउनुहोस्',
}
