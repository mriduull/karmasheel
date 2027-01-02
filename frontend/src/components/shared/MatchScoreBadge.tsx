import { displayNumber } from '@/i18n/digits'
import { useTranslation } from 'react-i18next'

interface MatchScoreBadgeProps {
  score: number
  /** What the number leaves out. Without it, it is a complete match score. */
  leavesOut?: 'distance' | 'travel'
}

/** A score shown as a simple labeled number ("92 out of 100 match"),
 * never a raw decimal (design spec §11). */
export function MatchScoreBadge({ score, leavesOut }: MatchScoreBadgeProps) {
  const { t } = useTranslation()

  return (
    <div className="flex max-w-32 shrink-0 flex-col items-center gap-0.5 rounded-md bg-surface-muted px-3 py-2 text-center">
      <span className="text-2xl font-semibold text-brand-primary">{displayNumber(t, Math.round(score))}</span>
      <span className="text-xs text-text-secondary">
        {leavesOut === 'distance'
          ? t('commute.score.withoutDistance')
          : leavesOut === 'travel'
            ? t('commute.score.withoutTravel')
            : t('match.outOf100')}
      </span>
    </div>
  )
}
