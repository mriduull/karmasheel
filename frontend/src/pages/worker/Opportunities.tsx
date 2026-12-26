import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useOpportunityAdvisory } from '@/hooks/useOpportunityAdvisory'
import { failureMessage } from '@/api/errors'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonCard } from '@/components/primitives/SkeletonCard'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { EmptyState } from '@/components/primitives/EmptyState'
import { RecommendationCard } from '@/components/shared/RecommendationCard'
import { MissingSkillRow } from '@/components/shared/MissingSkillRow'
import { StoredText } from '@/components/primitives/StoredText'
import { useFormatters } from '@/lib/useFormatters'
import { textLanguage } from '@/i18n/language'
import { categoryName, subcategoryName } from '@/i18n/taxonomy'
import { JobStatusBadge } from '@/components/shared/JobStatusBadge'

/**
 * `GET /api/recommendations/opportunities/` — near-miss jobs plus ranked
 * missing-skill suggestions (recommendations/views.py:OpportunityAdvisoryView,
 * recommendations/advisory.py). Distinct from Recommended Jobs: these are
 * jobs the worker does NOT yet strongly match, shown specifically to
 * explain what would help.
 */
export function WorkerOpportunities() {
  const { t } = useTranslation()
  const format = useFormatters()
  const advisoryQuery = useOpportunityAdvisory()

  return (
    <PageContainer>
      <h1 className="text-2xl font-semibold text-text-primary">{t('recommendations.opportunities.title')}</h1>
      <p className="mt-1 max-w-2xl text-base text-text-secondary">
        {t('recommendations.opportunities.intro')}
      </p>

      <div className="mt-6">
        {advisoryQuery.isLoading && (
          <div className="flex flex-col gap-4">
            <SkeletonCard />
            <SkeletonCard />
          </div>
        )}

        {advisoryQuery.isError && (
          <ErrorBanner
            message={failureMessage(advisoryQuery.error, t)}
            onRetry={() => advisoryQuery.refetch()}
          />
        )}

        {advisoryQuery.isSuccess &&
          advisoryQuery.data.near_miss_jobs.length === 0 &&
          advisoryQuery.data.missing_skills.length === 0 && (
            <EmptyState
              title={t('recommendations.opportunities.emptyTitle')}
              description={t('recommendations.opportunities.emptyBody')}
              action={
                <Link to="/worker/recommendations" className="font-semibold text-brand-primary hover:underline">
                  {t('recommendations.opportunities.viewRecommended')}
                </Link>
              }
            />
          )}

        {advisoryQuery.isSuccess && advisoryQuery.data.near_miss_jobs.length > 0 && (
          <section>
            <h2 className="mb-3 text-lg font-semibold text-text-primary">{t('recommendations.opportunities.nearMiss')}</h2>
            <div className="flex flex-col gap-4">
              {advisoryQuery.data.near_miss_jobs.map((recommendation, index) => (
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
                        {format.wage(recommendation.job.wage_type, recommendation.job.wage_amount)} ·{' '}
                        {format.workType(recommendation.job.work_type)}
                      </p>
                      <div className="mt-1">
                        <JobStatusBadge status={recommendation.job.status} />
                      </div>
                    </div>
                  }
                  footer={
                    <Link
                      to={`/jobs/${recommendation.job.id}`}
                      className="text-sm font-semibold text-brand-primary hover:underline"
                    >
                      {t('jobs.viewJob')}
                    </Link>
                  }
                />
              ))}
            </div>
          </section>
        )}

        {advisoryQuery.isSuccess && advisoryQuery.data.missing_skills.length > 0 && (
          <section className="mt-8">
            <h2 className="mb-1 text-lg font-semibold text-text-primary">{t('recommendations.opportunities.skills')}</h2>
            <p className="mb-3 text-sm text-text-secondary">
              {t('recommendations.opportunities.skillsIntro')}
            </p>
            <div className="flex flex-col gap-3">
              {(() => {
                const jobTitleById = new Map(
                  advisoryQuery.data.near_miss_jobs.map((rec) => [rec.job.id, rec.job.title]),
                )
                return advisoryQuery.data.missing_skills.map((advisory) => (
                  <MissingSkillRow key={advisory.skill.id} advisory={advisory} jobTitleById={jobTitleById} />
                ))
              })()}
            </div>
            <Link
              to="/worker/profile"
              className="mt-4 inline-block text-sm font-semibold text-brand-primary hover:underline"
            >
              {t('recommendations.opportunities.updateSkills')}
            </Link>
          </section>
        )}
      </div>
    </PageContainer>
  )
}
