import type { TFunction } from 'i18next'
import { serverText } from '@/i18n/messages'
import { TRANSPORT_MODES, type Commute, type RoadCoverage, type TransportMode } from '@/types/commute'

/** Whether an answer has the format with road distances. The flag of the backend decides,
 * and no request tells it: a list, or an object without `ranking`, is the old format. */
export const hasRoadCoverage = <Road extends RoadCoverage>(answer: Road | object): answer is Road =>
  !Array.isArray(answer) && 'ranking' in answer

/** The distance, or null if it is not known. Null must never be shown as 0. */
export const knownDistance = (commute: Commute) => (commute.state === 'verified' ? commute.distance_km : null)

/** Why there is no distance, also for a state that this version does not know. */
export const commuteStateText = (t: TFunction, state: string) =>
  serverText(t, '', { code: `commute_state_${state}`, params: {} }) || t('commute.unknownReason')

/** How much was checked, or null for a ranking that this version does not know. */
export const rankingText = (t: TFunction, ranking: string) =>
  serverText(t, '', { code: `commute_ranking_${ranking}`, params: {} }) || null

const PROFILE_STATES = ['no_consent', 'no_location', 'mode_unspecified', 'mode_unsupported']
/** Whether the worker can change this in their profile. */
export const isProfileState = (state: string) => PROFILE_STATES.includes(state)

export const isTransportMode = (value: unknown): value is TransportMode =>
  TRANSPORT_MODES.some((mode) => mode === value)
