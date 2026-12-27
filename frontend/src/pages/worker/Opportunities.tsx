import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useOpportunityAdvisory } from '@/hooks/useOpportunityAdvisory'
import { failureMessage } from '@/api/errors'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonCard } from '@/components/primitives/SkeletonCard'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { EmptyState } from '@/components/primitives/EmptyState'
import { JobRecommendationCard, RecommendedJobHeader } from '@/components/shared/JobRecommendationCard'
import { MissingSkillRow } from '@/components/shared/MissingSkillRow'
import { RoadGroups } from '@/components/shared/RoadGroups'
import { hasRoadCoverage } from '@/lib/commute'
import type {
  JobRecommendation,
  OpportunityAdvisory,
  RoadJobRecommendation,
  RoadOpportunityAdvisory,
} from '@/types/recommendation'

/**
 * `GET /api/recommendations/opportunities/` — near-miss jobs plus ranked
 * missing-skill suggestions (recommendations/views.py:OpportunityAdvisoryView,
 * recommendations/advisory.py). Distinct from Recommended Jobs: these are
 * jobs the worker does NOT yet strongly match, shown specifically to
 * explain what would help.
 */
export function WorkerOpportunities() {
  const { t } = useTranslation()
  const advisoryQuery = useOpportunityAdvisory()

  return (
    <PageContainer>
      <h1 className="text-2xl font-semibold text-text-primary">{t('recommendations.opportunities.title')}</h1>
      <p className="mt-1 max-w-2xl text-base text-text-secondary">
        {t('recommendations.opportunities.intro')}
      </p>
      <p className="mt-2 max-w-2xl text-sm text-text-secondary">{t('match.estimateNote')}</p>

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

        {advisoryQuery.isSuccess && <Advisory answer={advisoryQuery.data} />}
      </div>
    </PageContainer>
  )
}

function Advisory({ answer }: { answer: OpportunityAdvisory | RoadOpportunityAdvisory }) {
  const { t } = useTranslation()
  const isRoad = hasRoadCoverage<RoadOpportunityAdvisory>(answer)
  const nearMisses: (JobRecommendation | RoadJobRecommendation)[] = isRoad
    ? [...answer.verified, ...answer.not_verified]
    : answer.near_miss_jobs
  const jobTitleById = new Map(nearMisses.map(({ job }) => [job.id, job.title]))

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
      header={<RecommendedJobHeader job={recommendation.job} />}
      footer={
        <div className="flex flex-col items-start gap-1">
          {'score_certain' in recommendation && recommendation.score_certain === false && (
            <p className="text-sm text-text-secondary">{t('recommendations.opportunities.uncertain')}</p>
          )}
          <Link
            to={`/jobs/${recommendation.job.id}`}
            className="text-sm font-semibold text-brand-primary hover:underline"
          >
            {t('jobs.viewJob')}
          </Link>
        </div>
      }
    />
  )

  const isEmpty = nearMisses.length === 0 && answer.missing_skills.length === 0

  return (
    <>
      {(nearMisses.length > 0 || isRoad) && (
        <section>
          {nearMisses.length > 0 && (
            <h2 className="mb-3 text-lg font-semibold text-text-primary">
              {t('recommendations.opportunities.nearMiss')}
            </h2>
          )}
          {isRoad ? (
            // With no jobs at all, it still says if not everything was checked.
            <RoadGroups
              answer={answer}
              className="flex flex-col gap-4"
              headingLevel="h3"
              usesProfile
              renderRow={(row, index, { isVerified, hideReason }) =>
                renderCard(row, isVerified ? index + 1 : undefined, hideReason)
              }
            />
          ) : (
            <div className="flex flex-col gap-4">
              {nearMisses.map((recommendation, index) => renderCard(recommendation, index + 1))}
            </div>
          )}
        </section>
      )}

      {isEmpty && (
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

      {answer.missing_skills.length > 0 && (
        <section className="mt-8">
          <h2 className="mb-1 text-lg font-semibold text-text-primary">{t('recommendations.opportunities.skills')}</h2>
          <p className="mb-3 text-sm text-text-secondary">
            {t('recommendations.opportunities.skillsIntro')}
          </p>
          <div className="flex flex-col gap-3">
            {answer.missing_skills.map((advisory) => (
              <MissingSkillRow
                key={advisory.skill.id}
                advisory={advisory}
                jobTitleById={jobTitleById}
              />
            ))}
          </div>
          <Link
            to="/worker/profile"
            className="mt-4 inline-block text-sm font-semibold text-brand-primary hover:underline"
          >
            {t('recommendations.opportunities.updateSkills')}
          </Link>
        </section>
      )}
    </>
  )
}
