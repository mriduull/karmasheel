import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useWorkerJobRecommendations } from '@/hooks/useWorkerJobRecommendations'
import { ApiError, failureMessage } from '@/api/errors'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonCard } from '@/components/primitives/SkeletonCard'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { EmptyState } from '@/components/primitives/EmptyState'
import { Button } from '@/components/primitives/Button'
import { RecommendationCard } from '@/components/shared/RecommendationCard'
import { RecommendationApplyAction } from '@/components/shared/RecommendationApplyAction'
import { StoredText } from '@/components/primitives/StoredText'
import { useFormatters } from '@/lib/useFormatters'
import { textLanguage } from '@/i18n/language'
import { categoryName, subcategoryName } from '@/i18n/taxonomy'
import { addressText } from '@/lib/address'
import { JobStatusBadge } from '@/components/shared/JobStatusBadge'

/**
 * `GET /api/recommendations/jobs/` — ranked, explained job recommendations
 * for the authenticated worker's own profile
 * (recommendations/views.py:WorkerJobRecommendationsView). Only fields the
 * API actually returns are rendered; nothing is reconstructed.
 */
export function WorkerRecommendations() {
  const { t } = useTranslation()
  const format = useFormatters()
  const recommendationsQuery = useWorkerJobRecommendations()

  return (
    <PageContainer>
      <h1 className="text-2xl font-semibold text-text-primary">{t('recommendations.jobs.title')}</h1>
      <p className="mt-1 text-base text-text-secondary">
        {t('recommendations.jobs.intro')}
      </p>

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

        {recommendationsQuery.isSuccess && recommendationsQuery.data.length === 0 && (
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

        {recommendationsQuery.isSuccess && recommendationsQuery.data.length > 0 && (
          <div className="flex flex-col gap-4">
            {recommendationsQuery.data.map((recommendation, index) => (
              <RecommendationCard
                key={recommendation.job.id}
                rank={index + 1}
                result={recommendation}
                header={
                  <div>
                    <Link
                      to={`/jobs/${recommendation.job.id}`}
                      className="text-lg font-semibold text-text-primary hover:underline"
                    >
                      <StoredText>{recommendation.job.title}</StoredText>
                    </Link>
                    <p className="text-sm text-text-secondary" lang={textLanguage(categoryName(t, recommendation.job))}>
                      {recommendation.job.employer_name} · {categoryName(t, recommendation.job)} /{' '}
                      {subcategoryName(t, recommendation.job)}
                    </p>
                    <p className="text-sm text-text-secondary">
                      <StoredText>{addressText(t, recommendation.job.address)}</StoredText>
                    </p>
                    <p className="text-sm text-text-secondary">
                      {format.wage(recommendation.job.wage_type, recommendation.job.wage_amount)} ·{' '}
                      {format.workType(recommendation.job.work_type)}
                    </p>
                    <div className="mt-1">
                      <JobStatusBadge status={recommendation.job.status} />
                    </div>
                  </div>
                }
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
            ))}
          </div>
        )}
      </div>
    </PageContainer>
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
