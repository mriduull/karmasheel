import { Trans, useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { useOwnerJob } from '@/hooks/useOwnerJob'
import { useJobCandidates } from '@/hooks/useJobCandidates'
import { failureMessage } from '@/api/errors'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonCard } from '@/components/primitives/SkeletonCard'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { EmptyState } from '@/components/primitives/EmptyState'
import { CandidateCard } from '@/components/shared/CandidateCard'
import { StoredText } from '@/components/primitives/StoredText'

/**
 * `GET /api/jobs/<id>/candidates/` — the coarse, unscored candidate pool
 * (jobs/views.py:JobCandidatesView, jobs/serializers.py:WorkerCandidateSerializer).
 * Deliberately distinct from Recommended Workers
 * (`/employer/jobs/:id/recommendations`): this list has no score, no
 * ranking, and is available to any employer regardless of verification
 * status (only `IsEmployer` is required, not `IsVerifiedEmployer`) — a
 * simple pre-filter, not the final ranked comparison.
 */
export function EmployerCandidates() {
  const { t } = useTranslation()
  const { id } = useParams<{ id: string }>()
  const jobQuery = useOwnerJob(id)
  const candidatesQuery = useJobCandidates(id)

  return (
    <PageContainer>
      <Link
        to={id ? `/employer/jobs/${id}` : '/employer/jobs'}
        className="mb-4 inline-flex items-center gap-1 text-sm font-semibold text-text-secondary hover:text-text-primary"
      >
        <ArrowLeft size={16} aria-hidden="true" />
        {t('jobs.mine.backToJob')}
      </Link>

      <h1 className="text-2xl font-semibold text-text-primary">{t('recommendations.candidates.title')}</h1>
      {jobQuery.isSuccess && <p className="mt-1 text-base text-text-secondary">
          <StoredText>{jobQuery.data.title}</StoredText>
        </p>}
      {jobQuery.isLoading && <SkeletonCard />}
      <p className="mt-2 max-w-2xl text-sm text-text-secondary">
        <Trans
          i18nKey="recommendations.candidates.intro"
          components={{
            page: (
              <Link
                to={`/employer/jobs/${id}/recommendations`}
                className="font-semibold text-brand-primary hover:underline"
              />
            ),
          }}
        />
      </p>

      <div className="mt-6">
        {candidatesQuery.isLoading && (
          <div className="flex flex-col gap-4">
            <SkeletonCard />
            <SkeletonCard />
          </div>
        )}

        {candidatesQuery.isError && (
          <ErrorBanner
            message={failureMessage(candidatesQuery.error, t)}
            onRetry={() => candidatesQuery.refetch()}
          />
        )}

        {candidatesQuery.isSuccess && candidatesQuery.data.length === 0 && (
          <EmptyState
            title={t('recommendations.candidates.emptyTitle')}
            description={t('recommendations.candidates.emptyBody')}
          />
        )}

        {candidatesQuery.isSuccess && candidatesQuery.data.length > 0 && (
          <div className="flex flex-col gap-4">
            {candidatesQuery.data.map((candidate) => (
              <CandidateCard key={candidate.id} candidate={candidate} />
            ))}
          </div>
        )}
      </div>
    </PageContainer>
  )
}
