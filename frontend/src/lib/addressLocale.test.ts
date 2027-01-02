import { expect, it } from 'vitest'
import i18next from '@/i18n'
import { addressText } from './address'

it('localizes known address components without translating business names', () => {
  const address = 'Patan Industries, New Baneshwor, Kathmandu, Nepal  '
  expect(addressText(i18next.getFixedT('en'), address)).toBe(address)
  expect(addressText(i18next.getFixedT('ne'), address)).toBe('Patan Industries, नयाँ बानेश्वर, काठमाडौं, नेपाल  ')
  expect(addressText(i18next.getFixedT('ne'), 'कोटेश्वर, KATHMANDU, 44600')).toBe('कोटेश्वर, काठमाडौं, ४४६००')
})
