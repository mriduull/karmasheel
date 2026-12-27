import type { ReactNode } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { Commute, RoadAnswer } from '@/types/commute'
import { commuteStateText, isProfileState, rankingText } from '@/lib/commute'

interface RoadGroupsProps<Row extends { commute: Commute }> {
  answer: RoadAnswer<Row>
  /** `hideReason` if the group says for all of its rows why the distance is not known. */
  renderRow: (row: Row, index: number, options: { isVerified: boolean; hideReason: boolean }) => ReactNode
  className: string
  headingLevel?: 'h2' | 'h3'
  /** Whether the place is that of the profile, so that the profile can solve a problem. */
  usesProfile: boolean
}

/** How much was looked up. Without it, a short list could be taken for a complete one. */
function CoverageNotice({ answer }: { answer: RoadAnswer<{ commute: Commute }> }) {
  const { t } = useTranslation()
  const isPartial = answer.ranking === 'limited' || answer.ranking === 'interrupted'
  const seconds = answer.retry_after_seconds
  const lines = [
    rankingText(t, answer.ranking),
    isPartial && answer.not_checked > 0 && t('commute.coverage.notChecked', { count: answer.not_checked }),
    !!answer.outside_radius && t('commute.coverage.outside', { count: answer.outside_radius }),
    !!seconds && t('commute.coverage.retry', { count: Math.ceil(seconds / 60) }),
  ].filter((line) => typeof line === 'string')

  if (lines.length === 0) return null
  return (
    <div
      role="status"
      className={`rounded-md px-4 py-3 text-sm ${
        isPartial ? 'bg-warning-bg text-warning-text' : 'bg-surface-muted text-text-secondary'
      }`}
    >
      {lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
    </div>
  )
}

function Attribution() {
  const link = (href: string) => (
    <a href={href} target="_blank" rel="noreferrer" className="underline" lang="en" />
  )
  return (
    <p className="text-xs text-text-secondary">
      <Trans
        i18nKey="commute.attribution"
        components={{
          geoapify: link('https://www.geoapify.com/'),
          osm: link('https://www.openstreetmap.org/copyright'),
        }}
      />
    </p>
  )
}

/**
 * The answer of every endpoint with road distances: how much was checked, then the jobs
 * with and without a known distance. Both groups keep the order of the backend and are
 * never mixed, because their scores are not made of the same things.
 */
export function RoadGroups<Row extends { commute: Commute }>({
  answer,
  renderRow,
  className,
  headingLevel: Heading = 'h2',
  usesProfile,
}: RoadGroupsProps<Row>) {
  const { t } = useTranslation()
  const { verified, not_verified: notVerified } = answer
  const states = new Set(notVerified.map((row) => row.commute.state))
  const sharedState = states.size === 1 && notVerified.length > 1 ? notVerified[0].commute.state : null
  const canUseProfile = usesProfile && [...states].some(isProfileState)

  return (
    <div className="flex flex-col gap-6">
      <CoverageNotice answer={answer} />

      {verified.length > 0 && (
        <section>
          <Heading className="mb-1 text-lg font-semibold text-text-primary">{t('commute.group.verified')}</Heading>
          <p className="mb-3 text-sm text-text-secondary">{t('commute.estimate')}</p>
          <div className={className}>
            {verified.map((row, index) => renderRow(row, index, { isVerified: true, hideReason: false }))}
          </div>
          <div className="mt-3">
            <Attribution />
          </div>
        </section>
      )}

      {notVerified.length > 0 && (
        <section>
          <Heading className="mb-1 text-lg font-semibold text-text-primary">{t('commute.group.notVerified')}</Heading>
          <p className="text-sm text-text-secondary">{t('commute.group.notVerifiedHint')}</p>
          {sharedState && (
            <p className="mt-1 text-sm font-semibold text-text-primary">{commuteStateText(t, sharedState)}</p>
          )}
          {canUseProfile && (
            <Link
              to="/worker/profile"
              className="mt-1 inline-block text-sm font-semibold text-brand-primary hover:underline"
            >
              {t('commute.openProfile')}
            </Link>
          )}
          <div className={`mt-3 ${className}`}>
            {notVerified.map((row, index) =>
              renderRow(row, index, { isVerified: false, hideReason: sharedState !== null }),
            )}
          </div>
        </section>
      )}
    </div>
  )
}
