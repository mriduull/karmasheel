import type { LocationValue } from '@/types/location'
import type { WorkerProfile } from '@/types/profile'

/** The place that is saved in a profile, or null. */
export function savedLocation(
  profile: Pick<WorkerProfile, 'address' | 'latitude' | 'longitude'>,
): LocationValue | null {
  return profile.latitude !== null && profile.longitude !== null
    ? {
        address: profile.address,
        latitude: Number(profile.latitude),
        longitude: Number(profile.longitude),
        placeId: null,
      }
    : null
}

export function isSamePlace(one: LocationValue | null, other: LocationValue | null): boolean {
  if (one === null || other === null) return one === other
  return one.address === other.address && one.latitude === other.latitude && one.longitude === other.longitude
}
