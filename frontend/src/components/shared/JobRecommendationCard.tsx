import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { JobRecommendation, RecommendedJobSummary, RoadJobRecommendation } from '@/types/recommendation'
import { StoredText } from '@/components/primitives/StoredText'
import { useFormatters } from '@/lib/useFormatters'
import { textLanguage } from '@/i18n/language'
import { categoryName, subcategoryName } from '@/i18n/taxonomy'
import { addressText } from '@/lib/address'
import { JobStatusBadge } from './JobStatusBadge'
import { RecommendationCard } from './RecommendationCard'
import { RoadDistance } from './RoadDistance'

interface JobRecommendationCardProps {
  rank?: number
  recommendation: JobRecommendation | RoadJobRecommendation
  /** See `RoadDistance`. */
  hideReason?: boolean
  header: ReactNode
  footer?: ReactNode
}

/** One job for a worker, in the format with road distances or the one with straight lines. */
export function JobRecommendationCard({
  rank,
  recommendation,
  hideReason,
  header,
  footer,
}: JobRecommendationCardProps) {
  const { t } = useTranslation()
  const shared = { rank, result: recommendation, header, footer }
  const skills = { label: t('match.score.skills'), score: recommendation.skill.skill_score }
  const distance = { label: t('match.score.distance'), score: recommendation.distance_score }
  const experience = { label: t('match.score.experience'), score: recommendation.experience_score }
  const availability = {
    label: t('match.score.availability'),
    score: recommendation.availability_preference_score,
  }
  const trust = { label: t('match.score.trust'), score: recommendation.reliability_verification_score }

  if (!('commute' in recommendation)) {
    const { distance_km: straightLine } = recommendation
    return (
      <RecommendationCard
        {...shared}
        score={recommendation.final_score}
        scores={[skills, distance, experience, availability, trust]}
        travel={
          <p className="text-sm text-text-secondary">
            {straightLine !== null
              ? t('match.straightLine', { distance: straightLine.toFixed(1) })
              : t('match.distanceUnknown')}
          </p>
        }
      />
    )
  }

  const { final_score: finalScore, score_range: range } = recommendation
  // The part about availability needs the distance too. The wage does not.
  const wage = { label: t('commute.score.wage'), score: recommendation.wage_compatibility_score }
  return (
    <RecommendationCard
      {...shared}
      score={finalScore ?? recommendation.score_without_commute}
      leavesOut={finalScore === null ? 'distance' : undefined}
      scores={
        availability.score === null
          ? [skills, distance, experience, wage, availability, trust]
          : [skills, distance, experience, availability, trust]
      }
      scoreNote={
        finalScore === null && range.length === 2
          ? t('commute.score.range', { low: Math.round(range[0]), high: Math.round(range[1]) })
          : undefined
      }
      travel={<RoadDistance commute={recommendation.commute} hideReason={hideReason} />}
    />
  )
}

/** Title, employer and terms of a recommended job. */
export function RecommendedJobHeader({ job, showAddress = false }: { job: RecommendedJobSummary; showAddress?: boolean }) {
  const { t } = useTranslation()
  const format = useFormatters()
  return (
    <div>
      <Link to={`/jobs/${job.id}`} className="text-lg font-semibold text-text-primary hover:underline">
        <StoredText>{job.title}</StoredText>
      </Link>
      <p className="text-sm text-text-secondary" lang={textLanguage(categoryName(t, job))}>
        {job.employer_name} · {categoryName(t, job)} / {subcategoryName(t, job)}
      </p>
      {showAddress && (
        <p className="text-sm text-text-secondary">
          <StoredText>{addressText(t, job.address)}</StoredText>
        </p>
      )}
      <p className="text-sm text-text-secondary">
        {format.wage(job.wage_type, job.wage_amount)} · {format.workType(job.work_type)}
      </p>
      <div className="mt-1">
        <JobStatusBadge status={job.status} />
      </div>
    </div>
  )
}
