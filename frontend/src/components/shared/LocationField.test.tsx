import i18next from '@/i18n'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useState } from 'react'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { en } from '@/i18n/locales/en'
import { ne } from '@/i18n/locales/ne'
import type { LocationValue } from '@/types/location'
import { LocationField } from './LocationField'

vi.mock('react-leaflet', () => import('@/test/mocks/reactLeaflet'))
vi.mock('@/lib/geoapify', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/geoapify')>()),
  searchPlaces: vi.fn(),
  reverseGeocode: vi.fn(),
  isGeoapifyConfigured: () => true,
}))
const { searchPlaces, reverseGeocode } = await import('@/lib/geoapify')

const SAVED: LocationValue = { address: 'Koteshwor, Kathmandu', latitude: 27.6778, longitude: 85.3488, placeId: null }
const onChange = vi.fn()
const getCurrentPosition = vi.fn()

function open(initial: LocationValue | null = SAVED) {
  function Harness() {
    const [value, setValue] = useState(initial)
    return (
      <LocationField
        label="Place"
        value={value}
        onChange={(next) => {
          onChange(next)
          setValue(next)
        }}
      />
    )
  }
  return { ...render(<Harness />), user: userEvent.setup() }
}
const toggle = () => screen.getByRole('button', { name: en.location.open })
const close = () => screen.getByRole('button', { name: 'Close' })

beforeEach(() => {
  vi.mocked(searchPlaces).mockReset()
  vi.mocked(reverseGeocode).mockReset()
  onChange.mockReset()
  getCurrentPosition.mockReset()
  vi.stubGlobal('navigator', { ...navigator, geolocation: { getCurrentPosition } })
})
afterEach(async () => {
  vi.unstubAllGlobals()
  await act(() => i18next.changeLanguage('en'))
})

describe('LocationField', () => {
  it('shows the saved place and the notice, and asks no outside service before it is opened', async () => {
    const { container } = open()
    expect(screen.getByText(SAVED.address)).toBeInTheDocument()
    expect(screen.getByText('27.677800')).toBeInTheDocument()
    expect(screen.getByText(en.location.privacyNotice)).toBeVisible()
    expect(toggle()).toHaveAccessibleDescription(en.location.privacyNotice)
    expect(screen.queryByTestId('location-map')).not.toBeInTheDocument()
    expect(screen.queryByLabelText(en.location.search)).not.toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
    for (const call of [searchPlaces, reverseGeocode, getCurrentPosition, onChange]) expect(call).not.toHaveBeenCalled()
  })

  it.each([['a saved place', SAVED], ['no place', null]])('changes nothing by opening and closing with %s', async (_, value) => {
    const { user } = open(value)
    await user.click(toggle())
    expect(screen.getByTestId('location-map')).toBeInTheDocument()
    expect(screen.getByText(en.location.privacyNotice)).toBeVisible()
    await user.click(close())
    expect(screen.queryByTestId('location-map')).not.toBeInTheDocument()
    expect(toggle()).toHaveFocus()
    for (const call of [reverseGeocode, getCurrentPosition, onChange]) expect(call).not.toHaveBeenCalled()
  })

  it('keeps a place that was chosen on the map after closing', async () => {
    vi.mocked(reverseGeocode).mockResolvedValue('Baneshwor, Kathmandu')
    const { user } = open()
    await user.click(toggle())
    await user.click(screen.getByRole('button', { name: 'Simulate marker drag' }))
    await screen.findByText('Baneshwor, Kathmandu')
    await user.click(close())
    expect(screen.getByText('Baneshwor, Kathmandu')).toBeInTheDocument()
    expect(screen.getByText('27.710000')).toBeInTheDocument()
  })

  it('never keeps the earlier address for a new point when closed before the address is known', async () => {
    let answer = (_address: string) => {}
    vi.mocked(reverseGeocode).mockImplementation(() => new Promise((resolve) => (answer = resolve)))
    const { user } = open()
    await user.click(toggle())
    await user.click(screen.getByRole('button', { name: 'Simulate map click' }))
    await user.click(close())
    await act(async () => answer('Late address'))
    expect(onChange).toHaveBeenCalledTimes(1)
    expect(screen.getByText('Selected map location')).toBeInTheDocument()
    expect(screen.queryByText(SAVED.address)).not.toBeInTheDocument()
  })

  it('can be cleared without opening the map', async () => {
    const { user } = open()
    await user.click(screen.getByRole('button', { name: 'Clear location' }))
    expect(onChange.mock.calls).toEqual([[null]])
    expect(screen.getByText('No place chosen yet.')).toBeInTheDocument()
    expect(screen.queryByTestId('location-map')).not.toBeInTheDocument()
  })

  it('is worded in Nepali', async () => {
    open()
    await act(() => i18next.changeLanguage('ne'))
    expect(screen.getByRole('button', { name: ne.location.open })).toHaveAccessibleDescription(ne.location.privacyNotice)
  })
})
