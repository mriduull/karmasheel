import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { useOwnerJob } from '@/hooks/useOwnerJob'
import { useJobWorkerRecommendations } from '@/hooks/useJobWorkerRecommendations'
import { useJobApplications } from '@/hooks/useJobApplications'
import { failureMessage } from '@/api/errors'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonCard } from '@/components/primitives/SkeletonCard'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { EmptyState } from '@/components/primitives/EmptyState'
import { RecommendationCard } from '@/components/shared/RecommendationCard'
import { EmployerCommuteLabel } from '@/components/shared/EmployerCommuteLabel'
import { SkillChipList } from '@/components/shared/SkillChipList'
import { ApplicationStatusChip } from '@/components/shared/ApplicationStatusChip'
import { StoredText } from '@/components/primitives/StoredText'

/**
 * `GET /api/recommendations/jobs/<job_id>/workers/` — ranked, explained
 * worker candidates for one of the requesting Employer's own jobs. The score leaves
 * out the way to work, and nothing here tells where a worker lives
 * (recommendations/views.py:JobWorkerRecommendationsView). Route is guarded
 * by `RequireVerifiedEmployer` (router.tsx) so an unverified employer never
 * reaches this component; the 403 branch below is a defensive fallback for
 * a race (e.g. verification revoked mid-session) or direct navigation.
 */
export function EmployerRecommendations() {
  const { t } = useTranslation()
  const { id } = useParams<{ id: string }>()
  const jobQuery = useOwnerJob(id)
  const recommendationsQuery = useJobWorkerRecommendations(id)
  // Cross-referenced against already-fetched application data (not a new
  // field invented on the recommendation response) to show an existing
  // application relationship where one exists.
  const applicationsQuery = useJobApplications(id ?? '')

  const statusByWorker = new Map(
    (applicationsQuery.data ?? []).map((application) => [application.worker_id ?? application.worker_username, application.status]),
  )

  return (
    <PageContainer>
      <Link
        to={id ? `/employer/jobs/${id}` : '/employer/jobs'}
        className="mb-4 inline-flex items-center gap-1 text-sm font-semibold text-text-secondary hover:text-text-primary"
      >
        <ArrowLeft size={16} aria-hidden="true" />
        {t('jobs.mine.backToJob')}
      </Link>

      <h1 className="text-2xl font-semibold text-text-primary">{t('recommendations.workers.title')}</h1>
      {jobQuery.isSuccess && <p className="mt-1 text-base text-text-secondary">
          <StoredText>{jobQuery.data.title}</StoredText>
        </p>}
      {jobQuery.isLoading && <SkeletonCard />}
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
          <ErrorBanner
            message={failureMessage(recommendationsQuery.error, t)}
            onRetry={() => recommendationsQuery.refetch()}
          />
        )}

        {recommendationsQuery.isSuccess && recommendationsQuery.data.length === 0 && (
          <EmptyState
            title={t('recommendations.workers.emptyTitle')}
            description={t('recommendations.workers.emptyBody')}
          />
        )}

        {recommendationsQuery.isSuccess && recommendationsQuery.data.length > 0 && (
          <div className="flex flex-col gap-4">
            {recommendationsQuery.data.map((recommendation, index) => {
              const existingStatus = statusByWorker.get(recommendation.worker.id) ?? statusByWorker.get(recommendation.worker.username)

              return (
                <RecommendationCard
                  key={recommendation.worker.id}
                  rank={index + 1}
                  result={recommendation}
                  score={recommendation.non_commute_compatibility}
                  leavesOut="travel"
                  scores={[
                    { label: t('match.score.skills'), score: recommendation.skill.skill_score },
                    { label: t('match.score.experience'), score: recommendation.experience_score },
                    { label: t('commute.score.wage'), score: recommendation.wage_compatibility_score },
                    { label: t('match.score.trust'), score: recommendation.reliability_verification_score },
                  ]}
                  travel={<EmployerCommuteLabel commute={recommendation.commute} />}
                  header={
                    <div>
                      <p className="text-lg font-semibold text-text-primary [overflow-wrap:anywhere]">
                        <StoredText>
                          {recommendation.worker.display_name || recommendation.worker.username}
                        </StoredText>
                      </p>
                      <p className="text-sm text-text-secondary">
                        {t('recommendations.workers.experience', {
                          count: recommendation.worker.experience_years,
                        })}{' '}
                        ·{' '}
                        {recommendation.worker.is_available
                          ? t('recommendations.workers.available')
                          : t('recommendations.workers.notAvailable')}
                      </p>
                      {recommendation.worker.expected_wage && (
                        <p className="text-sm text-text-secondary">
                          {t('recommendations.workers.expects', {
                            amount: recommendation.worker.expected_wage,
                          })}
                        </p>
                      )}
                      <div className="mt-2">
                        <SkillChipList skills={recommendation.worker.skills} />
                      </div>
                      {existingStatus && (
                        <div className="mt-2">
                          <p className="mb-1 text-xs text-text-secondary">{t('recommendations.workers.alreadyApplied')}</p>
                          <ApplicationStatusChip status={existingStatus} viewerRole="EMPLOYER" />
                        </div>
                      )}
                    </div>
                  }
                />
              )
            })}
          </div>
        )}
      </div>
    </PageContainer>
  )
}
