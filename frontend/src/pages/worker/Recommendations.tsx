import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useWorkerJobRecommendations } from '@/hooks/useWorkerJobRecommendations'
import { ApiError, failureMessage } from '@/api/errors'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonCard } from '@/components/primitives/SkeletonCard'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { EmptyState } from '@/components/primitives/EmptyState'
import { Button } from '@/components/primitives/Button'
import { JobRecommendationCard, RecommendedJobHeader } from '@/components/shared/JobRecommendationCard'
import { RecommendationApplyAction } from '@/components/shared/RecommendationApplyAction'
import { RoadGroups } from '@/components/shared/RoadGroups'
import { hasRoadCoverage } from '@/lib/commute'
import type { JobRecommendation, RoadJobRecommendation, RoadRecommendations } from '@/types/recommendation'

/**
 * `GET /api/recommendations/jobs/` — ranked, explained job recommendations
 * for the authenticated worker's own profile
 * (recommendations/views.py:WorkerJobRecommendationsView). Only fields the
 * API actually returns are rendered; nothing is reconstructed. The backend sends a
 * list with straight-line distances, or two groups with road distances.
 */
export function WorkerRecommendations() {
  const { t } = useTranslation()
  const recommendationsQuery = useWorkerJobRecommendations()

  return (
    <PageContainer>
      <h1 className="text-2xl font-semibold text-text-primary">{t('recommendations.jobs.title')}</h1>
      <p className="mt-1 text-base text-text-secondary">
        {t('recommendations.jobs.intro')}
      </p>
      <p className="mt-2 max-w-2xl text-sm text-text-secondary">{t('match.estimateNote')}</p>

      <div className="mt-6">
        {recommendationsQuery.isLoading && (
          <div className="flex flex-col gap-4">
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
          </div>
        )}

        {recommendationsQuery.isError && (
          <RecommendationsError error={recommendationsQuery.error} onRetry={() => recommendationsQuery.refetch()} />
        )}

        {recommendationsQuery.isSuccess && <Matches answer={recommendationsQuery.data} />}
      </div>
    </PageContainer>
  )
}

function Matches({ answer }: { answer: JobRecommendation[] | RoadRecommendations }) {
  const { t } = useTranslation()

  const renderCard = (
    recommendation: JobRecommendation | RoadJobRecommendation,
    rank: number | undefined,
    hideReason?: boolean,
  ) => (
    <JobRecommendationCard
      key={recommendation.job.id}
      rank={rank}
      recommendation={recommendation}
      hideReason={hideReason}
      header={<RecommendedJobHeader job={recommendation.job} showAddress />}
      footer={
        <div className="flex flex-wrap items-center gap-3">
          <Link
            to={`/jobs/${recommendation.job.id}`}
            className="text-sm font-semibold text-brand-primary hover:underline"
          >
            {t('jobs.viewJob')}
          </Link>
          <RecommendationApplyAction job={recommendation.job} />
        </div>
      }
    />
  )

  const isRoad = hasRoadCoverage<RoadRecommendations>(answer)
  const count = isRoad ? answer.verified.length + answer.not_verified.length : answer.length

  return (
    <div className="flex flex-col gap-4">
      {isRoad ? (
        // With no jobs at all, it still says if not everything was checked.
        <RoadGroups
          answer={answer}
          className="flex flex-col gap-4"
          usesProfile
          renderRow={(row, index, { isVerified, hideReason }) =>
            renderCard(row, isVerified ? index + 1 : undefined, hideReason)
          }
        />
      ) : (
        answer.map((recommendation, index) => renderCard(recommendation, index + 1))
      )}
      {count === 0 && (
        <EmptyState
          title={t('recommendations.jobs.emptyTitle')}
          description={t('recommendations.jobs.emptyBody')}
          action={
            <Link to="/jobs">
              <Button variant="primary">{t('recommendations.jobs.browse')}</Button>
            </Link>
          }
        />
      )}
    </div>
  )
}

function RecommendationsError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const { t } = useTranslation()
  if (error instanceof ApiError && error.status === 404) {
    return (
      <EmptyState
        title={t('recommendations.jobs.noProfileTitle')}
        description={t('recommendations.jobs.noProfileBody')}
        action={
          <Link to="/worker/profile">
            <Button variant="primary">{t('recommendations.jobs.completeProfile')}</Button>
          </Link>
        }
      />
    )
  }

  return (
    <ErrorBanner
      message={failureMessage(error, t)}
      onRetry={onRetry}
    />
  )
}
