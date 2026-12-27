import { useId, useState, type FormEvent } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { LocateFixed, MapPinned } from 'lucide-react'
import { useWorkerProfile } from '@/hooks/useWorkerProfile'
import { isTransportMode } from '@/lib/commute'
import { useGeolocation } from '@/lib/useGeolocation'
import { TRANSPORT_MODES, type TransportMode } from '@/types/commute'
import type { RoadSearch } from '@/types/job'
import type { LocationValue } from '@/types/location'
import { Button } from '@/components/primitives/Button'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { LocationPicker } from './LocationPicker'

/** At most 30 (recommendations/browsing.py:MAX_KM). */
const DISTANCE_OPTIONS_KM = [5, 10, 20, 30]

const SELECT_CLASS =
  'min-h-touch w-full min-w-0 rounded-sm border border-text-secondary/30 bg-surface px-3 text-base text-text-primary focus:border-brand-primary'

export type RoadStart = { from: 'home'; max_distance_km: number } | ({ from: 'place' } & RoadSearch)

interface RoadSearchPanelProps {
  /** Only a signed-in worker has a saved location to search from. */
  canUseHome: boolean
  isSearching: boolean
  onSearch: (start: RoadStart) => void
}

/**
 * Asks where to start, how to travel and how far. Nothing is sent before the button is
 * pressed, and each press is one search. For another place, that press beside the
 * notice is the permission; for the saved location it is the consent in the profile.
 * The place is kept only in this component.
 */
export function RoadSearchPanel({ canUseHome, isSearching, onSearch }: RoadSearchPanelProps) {
  const { t } = useTranslation()
  const id = useId()
  const geolocation = useGeolocation()
  const [from, setFrom] = useState<RoadStart['from']>(canUseHome ? 'home' : 'place')
  const [source, setSource] = useState<'current' | 'map' | null>(null)
  const [mapPlace, setMapPlace] = useState<LocationValue | null>(null)
  const [mode, setMode] = useState<TransportMode | null>(null)
  const [distance, setDistance] = useState<number | null>(null)
  const [isIncomplete, setIsIncomplete] = useState(false)

  const currentPlace =
    geolocation.status === 'success' && geolocation.latitude !== null && geolocation.longitude !== null
      ? { latitude: geolocation.latitude, longitude: geolocation.longitude }
      : null
  const place = source === 'map' ? mapPlace : source === 'current' ? currentPlace : null

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (distance === null || (from === 'place' && (!place || !mode))) {
      setIsIncomplete(true)
      return
    }
    setIsIncomplete(false)
    if (from === 'home') {
      onSearch({ from, max_distance_km: distance })
    } else if (place && mode) {
      const { latitude, longitude } = place
      onSearch({ from, latitude, longitude, mode, max_distance_km: distance })
    }
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-4">
      {canUseHome && (
        <fieldset className="flex flex-col gap-1">
          <legend className="mb-1 text-base font-semibold text-text-primary">{t('commute.browse.from')}</legend>
          {(['home', 'place'] as const).map((option) => (
            <label key={option} className="flex min-h-touch items-center gap-2 text-base text-text-primary">
              <input
                type="radio"
                name={`${id}-from`}
                checked={from === option}
                onChange={() => {
                  setFrom(option)
                  setIsIncomplete(false)
                }}
                className="h-5 w-5"
              />
              {t(`commute.browse.${option}`)}
            </label>
          ))}
        </fieldset>
      )}

      {from === 'home' ? (
        <SavedPlaceHint />
      ) : (
        <div className="flex flex-col gap-3">
          <p className="text-sm text-text-secondary">{t('commute.browse.placeHint')}</p>
          {/* Before the map is opened, because opening it already contacts the outside services. */}
          <p id={`${id}-map-note`} className="text-sm text-text-secondary">
            {t('commute.browse.mapNote')}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              variant="secondary"
              isLoading={geolocation.status === 'loading'}
              onClick={() => {
                setSource('current')
                geolocation.request()
              }}
            >
              <LocateFixed size={18} aria-hidden="true" />
              {t('commute.browse.useCurrent')}
            </Button>
            <Button
              type="button"
              variant="secondary"
              aria-expanded={source === 'map'}
              aria-describedby={`${id}-map-note`}
              onClick={() => setSource('map')}
            >
              <MapPinned size={18} aria-hidden="true" />
              {t('commute.browse.chooseOnMap')}
            </Button>
          </div>
          <p role="status" className="text-sm font-medium text-text-primary">
            {!place
              ? t('commute.browse.noPlace')
              : source === 'map'
                ? t('commute.browse.mapChosen')
                : t('commute.browse.currentChosen')}
          </p>
          {source === 'current' && geolocation.status === 'denied' && (
            <p className="text-sm text-text-secondary">{t('jobs.filter.locationDenied')}</p>
          )}
          {source === 'current' && geolocation.status === 'error' && (
            <p className="text-sm text-text-secondary">{t('jobs.filter.locationError')}</p>
          )}
          {source === 'current' && geolocation.status === 'unsupported' && (
            <p className="text-sm text-text-secondary">{t('jobs.filter.locationUnsupported')}</p>
          )}
          {source === 'map' && (
            <LocationPicker
              label={t('commute.browse.mapLabel')}
              value={mapPlace}
              onChange={setMapPlace}
              forOneSearch
            />
          )}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {from === 'place' && (
          <div className="flex flex-col gap-1">
            <label htmlFor={`${id}-mode`} className="text-base font-semibold text-text-primary">
              {t('commute.browse.mode')}
            </label>
            <select
              id={`${id}-mode`}
              className={SELECT_CLASS}
              value={mode ?? ''}
              onChange={(event) => setMode(isTransportMode(event.target.value) ? event.target.value : null)}
            >
              <option value="">{t('commute.browse.chooseMode')}</option>
              {TRANSPORT_MODES.map((option) => (
                <option key={option} value={option}>
                  {t(`commute.mode.${option}`)}
                </option>
              ))}
            </select>
            {mode === 'transit' && (
              <p className="text-sm text-text-secondary">{t('server.commute_state_mode_unsupported')}</p>
            )}
          </div>
        )}
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-distance`} className="text-base font-semibold text-text-primary">
            {t('commute.browse.distance')}
          </label>
          <select
            id={`${id}-distance`}
            className={SELECT_CLASS}
            value={distance ?? ''}
            onChange={(event) => setDistance(event.target.value ? Number(event.target.value) : null)}
          >
            <option value="">{t('commute.browse.chooseDistance')}</option>
            {DISTANCE_OPTIONS_KM.map((km) => (
              <option key={km} value={km}>
                {t('jobs.filter.within', { km })}
              </option>
            ))}
          </select>
        </div>
      </div>

      {isIncomplete && (
        <ErrorBanner
          message={t(from === 'home' ? 'commute.browse.incompleteHome' : 'commute.browse.incomplete')}
        />
      )}

      {from === 'place' && (
        <p id={`${id}-notice`} className="rounded-md whitespace-pre-line bg-surface-muted p-3 text-sm text-text-primary">
          {t('server.road_browse_notice')}
        </p>
      )}
      <Button
        type="submit"
        variant="primary"
        isLoading={isSearching}
        aria-describedby={from === 'place' ? `${id}-notice` : undefined}
        className="self-start"
      >
        {t('commute.browse.submit')}
      </Button>
    </form>
  )
}

/** The saved way of travelling is used without asking again, so it must be visible. */
function SavedPlaceHint() {
  const { t } = useTranslation()
  const preference = useWorkerProfile().data?.transport_preference
  return (
    <div className="text-sm text-text-secondary">
      <p>
        <Trans
          i18nKey="commute.browse.homeHint"
          components={{
            page: <Link to="/worker/profile" className="font-semibold text-brand-primary underline" />,
          }}
        />
      </p>
      {preference && (
        <p className="mt-1 font-medium text-text-primary">
          {t('commute.browse.homeMode', {
            mode: isTransportMode(preference) ? t(`commute.mode.${preference}`) : t('commute.settings.none'),
          })}
        </p>
      )}
    </div>
  )
}
