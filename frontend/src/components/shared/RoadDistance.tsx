import { useTranslation } from 'react-i18next'
import { Route } from 'lucide-react'
import type { Commute } from '@/types/commute'
import { commuteStateText, isTransportMode, knownDistance } from '@/lib/commute'

interface RoadDistanceProps {
  commute: Commute
  /** Leave out the reason if the group already gives it for all of its rows. */
  hideReason?: boolean
}

/** The way to one job: a distance by road and a rough time, or that it is not known and
 * why. No links, because it is also used inside the link of a job card. */
export function RoadDistance({ commute, hideReason = false }: RoadDistanceProps) {
  const { t } = useTranslation()
  const distance = knownDistance(commute)

  if (distance === null) {
    return (
      <div className="text-sm text-text-secondary">
        <p className="font-semibold">{t('commute.unknown')}</p>
        {!hideReason && <p>{commuteStateText(t, commute.state)}</p>}
      </div>
    )
  }

  const minutes = commute.duration_minutes
  const parts: string[] = [t('commute.byRoad', { distance: distance.toFixed(1) })]
  if (minutes !== null) {
    parts.push(minutes < 1 ? t('commute.underMinute') : t('commute.duration', { count: minutes }))
  }

  return (
    <div className="text-sm text-text-secondary">
      <p className="flex items-start gap-1 font-semibold text-text-primary">
        <Route size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
        <span>{parts.join(' · ')}</span>
      </p>
      {isTransportMode(commute.mode) && <p>{t(`commute.mode.${commute.mode}`)}</p>}
      {commute.confidence === 'reduced' && <p>{t('commute.reduced')}</p>}
      {commute.radius === 'borderline' && <p>{t('commute.borderline')}</p>}
      {commute.radius === 'outside' && <p>{t('commute.outside')}</p>}
    </div>
  )
}
