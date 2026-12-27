import type { TFunction } from 'i18next'

/**
 * Saved as the address when a chosen point has no known one. They are data, so
 * they stay in English whatever the interface language; `addressText` words
 * them for the reader.
 */
export const MAP_POINT_ADDRESS = 'Selected map location'
export const UNNAMED_PLACE = 'Unnamed place'

/** An address as people should see it. Real addresses are shown as saved. */
export function addressText(t: TFunction, address: string): string {
  if (address === MAP_POINT_ADDRESS) return t('location.mapPoint')
  if (address === UNNAMED_PLACE) return t('location.unnamedPlace')
  return address
}
