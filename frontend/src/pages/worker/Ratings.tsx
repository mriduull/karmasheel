import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useRatingSummary } from '@/hooks/useRatingSummary'
import { failureMessage } from '@/api/errors'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonCard } from '@/components/primitives/SkeletonCard'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { RatingSummaryCard } from '@/components/shared/RatingSummaryCard'

/**
 * `GET /api/applications/ratings/summary/` — read-only aggregate. Rating
 * submission itself happens inline from each `COMPLETED` row on
 * `/worker/applications` (`RateEngagementButton`), not from this screen —
 * there is no bulk "list all my ratings" endpoint
 * (docs/FRONTEND_IMPLEMENTATION_PLAN.md §1/§3, correction #3).
 */
export function WorkerRatings() {
  const { t } = useTranslation()
  const summaryQuery = useRatingSummary()

  return (
    <PageContainer>
      <h1 className="text-2xl font-semibold text-text-primary">{t('ratings.title')}</h1>
      <p className="mt-1 text-base text-text-secondary">
        {t('ratings.introWorker')}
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
        <Trans
          i18nKey="ratings.whereWorker"
          components={{ page: <Link to="/worker/applications" className="font-semibold text-brand-primary hover:underline" /> }}
        />
      </p>
    </PageContainer>
  )
}
