import { useTranslation } from 'react-i18next'
import { useRatingSummary } from '@/hooks/useRatingSummary'
import { failureMessage } from '@/api/errors'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonCard } from '@/components/primitives/SkeletonCard'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { RatingSummaryCard } from '@/components/shared/RatingSummaryCard'

/**
 * `GET /api/applications/ratings/summary/` — read-only aggregate, as rated
 * by workers. Rating submission itself happens inline from each
 * `COMPLETED` row on a job's Applications screen (`RateEngagementButton`),
 * not from this screen — identical pattern to Worker Ratings, per
 * docs/FRONTEND_IMPLEMENTATION_PLAN.md's Phase F4 correction #3.
 */
export function EmployerRatings() {
  const { t } = useTranslation()
  const summaryQuery = useRatingSummary()

  return (
    <PageContainer>
      <h1 className="text-2xl font-semibold text-text-primary">{t('ratings.title')}</h1>
      <p className="mt-1 text-base text-text-secondary">
        {t('ratings.introEmployer')}
      </p>

      <div className="mt-6 max-w-sm">
        {summaryQuery.isLoading && <SkeletonCard />}

        {summaryQuery.isError && (
          <ErrorBanner
            message={failureMessage(summaryQuery.error, t)}
            onRetry={() => summaryQuery.refetch()}
          />
        )}

        {summaryQuery.isSuccess && <RatingSummaryCard summary={summaryQuery.data} />}
      </div>

      <p className="mt-6 text-sm text-text-secondary">
        {t('ratings.whereEmployer')}
      </p>
    </PageContainer>
  )
}
