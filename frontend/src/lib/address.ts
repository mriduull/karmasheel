import { nepaliDigits } from '@/i18n/digits'
import type { TFunction } from 'i18next'

/**
 * Saved as the address when a chosen point has no known one. They are data, so
 * they stay in English whatever the interface language; `addressText` words
 * them for the reader.
 */
export const MAP_POINT_ADDRESS = 'Selected map location'
export const UNNAMED_PLACE = 'Unnamed place'

// Match complete address components only, never parts of businesses or street names.
const places = new Map<string, string>([
  ['kathmandu', 'काठमाडौं'], ['lalitpur', 'ललितपुर'], ['bhaktapur', 'भक्तपुर'],
  ['nepal', 'नेपाल'], ['bagmati', 'बागमती'], ['bagmati province', 'बागमती प्रदेश'],
  ['dhumbarahi', 'धुम्बाराही'], ['hadigaun', 'हाँडीगाउँ'], ['chabahil', 'चाबहिल'],
  ['maharajgunj', 'महाराजगञ्ज'], ['baluwatar', 'बालुवाटार'], ['maitidevi', 'मैतीदेवी'],
  ['baneshwor', 'बानेश्वर'], ['new baneshwor', 'नयाँ बानेश्वर'], ['sankhamul', 'शंखमूल'],
  ['thapathali', 'थापाथली'], ['maitighar', 'माइतीघर'], ['durbarmarg', 'दरबारमार्ग'],
  ['putalisadak', 'पुतलीसडक'], ['bagbazar', 'बागबजार'], ['tripureshwor', 'त्रिपुरेश्वर'],
  ['kalanki', 'कलंकी'], ['kuleshwor', 'कुलेश्वर'], ['koteshwor', 'कोटेश्वर'],
  ['sinamangal', 'सिनामंगल'], ['boudha', 'बौद्ध'], ['gaushala', 'गौशाला'],
  ['gongabu', 'गोंगबु'], ['chyasal', 'च्यासल'], ['kupandole', 'कुपण्डोल'],
  ['jawalakhel', 'जावलाखेल'], ['pulchowk', 'पुल्चोक'], ['patan dhoka', 'पाटन ढोका'],
  ['lagankhel', 'लगनखेल'], ['satdobato', 'सातदोबाटो'], ['ekantakuna', 'एकान्तकुना'],
  ['sanepa', 'सानेपा'], ['bhaisepati', 'भैंसेपाटी'], ['imadol', 'इमाडोल'],
  ['gwarko', 'ग्वार्को'], ['balkumari', 'बालकुमारी'], ['suryabinayak', 'सूर्यविनायक'],
  ['sallaghari', 'सल्लाघारी'], ['thimi', 'ठिमी'], ['lokanthali', 'लोकन्थली'],
  ['lazimpat', 'लाजिम्पाट'], ['old baneshwor', 'पुरानो बानेश्वर'], ['battisputali', 'बत्तीसपुतली'],
  ['patan', 'पाटन'], ['pokhara', 'पोखरा'], ['kirtipur', 'कीर्तिपुर'],
  ['thamel', 'ठमेल'], ['boudhanath', 'बौद्धनाथ'], ['kathmandu valley', 'काठमाडौं उपत्यका'],
])

export function addressText(t: TFunction, address: string): string {
  if (address === MAP_POINT_ADDRESS) return t('location.mapPoint')
  if (address === UNNAMED_PLACE) return t('location.unnamedPlace')
  if ((t('language.code') as string) !== 'ne') return address
  return nepaliDigits(address.replace(/[^,]+/g, part => {
    const name = part.trim()
    const translated = places.get(name.toLowerCase())
    return translated ? part.replace(name, translated) : part
  }))
}
