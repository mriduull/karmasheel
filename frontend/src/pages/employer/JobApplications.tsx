import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { useOwnerJob } from '@/hooks/useOwnerJob'
import { useJobApplications } from '@/hooks/useJobApplications'
import { failureMessage } from '@/api/errors'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonCard } from '@/components/primitives/SkeletonCard'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { EmptyState } from '@/components/primitives/EmptyState'
import { ApplicantCard } from '@/components/shared/ApplicantCard'
import type { ApplicationStatus } from '@/types/application'
import { StoredText } from '@/components/primitives/StoredText'

const FILTER_GROUPS = ['ALL', 'NEW', 'IN_PROGRESS', 'CLOSED_OUT'] as const
type FilterGroup = (typeof FILTER_GROUPS)[number]

const GROUP_STATUSES: Record<Exclude<FilterGroup, 'ALL'>, ApplicationStatus[]> = {
  NEW: ['APPLIED'],
  IN_PROGRESS: ['SHORTLISTED', 'CONTACTED', 'HIRED'],
  CLOSED_OUT: ['REJECTED', 'WITHDRAWN', 'COMPLETED', 'CANCELLED'],
}

/**
 * `/employer/jobs/:id/applications` — the only way to reach any
 * applicant view; there is no employer-wide applicants screen (no
 * endpoint supports one, confirmed against `applications/urls.py` and
 * `jobs/urls.py`). Ownership is enforced server-side by
 * `JobApplicationsView` (403 for a non-owner) and, separately, by
 * `useOwnerJob` for the job-context header.
 */
export function EmployerJobApplications() {
  const { t } = useTranslation()
  const { id } = useParams<{ id: string }>()
  const jobQuery = useOwnerJob(id)
  const applicationsQuery = useJobApplications(id ?? '')
  const [filter, setFilter] = useState<FilterGroup>('ALL')

  const applications = applicationsQuery.data ?? []
  const filteredApplications =
    filter === 'ALL' ? applications : applications.filter((app) => GROUP_STATUSES[filter].includes(app.status))

  return (
    <PageContainer>
      <Link
        to={id ? `/employer/jobs/${id}` : '/employer/jobs'}
        className="mb-4 inline-flex items-center gap-1 text-sm font-semibold text-text-secondary hover:text-text-primary"
      >
        <ArrowLeft size={16} aria-hidden="true" />
        {t('jobs.mine.backToJob')}
      </Link>

      <h1 className="mb-1 text-2xl font-semibold text-text-primary">{t('applications.forJob.title')}</h1>
      {jobQuery.isSuccess && <p className="mb-6 text-base text-text-secondary">
          <StoredText>{jobQuery.data.title}</StoredText>
        </p>}
      {jobQuery.isLoading && <SkeletonCard />}

      {applicationsQuery.isLoading && (
        <div className="flex flex-col gap-4">
          <SkeletonCard />
          <SkeletonCard />
        </div>
      )}

      {applicationsQuery.isError && (
        <ErrorBanner
          message={failureMessage(applicationsQuery.error, t)}
          onRetry={() => applicationsQuery.refetch()}
        />
      )}

      {applicationsQuery.isSuccess && applications.length === 0 && (
        <EmptyState title={t('applications.forJob.emptyTitle')} description={t('applications.forJob.emptyBody')} />
      )}

      {applicationsQuery.isSuccess && applications.length > 0 && (
        <>
          <div role="tablist" aria-label={t('applications.forJob.filterLabel')} className="mb-4 flex flex-wrap gap-2">
            {FILTER_GROUPS.map((value) => (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={filter === value}
                onClick={() => setFilter(value)}
                className={`min-h-touch rounded-sm px-4 text-base font-semibold ${
                  filter === value
                    ? 'bg-brand-primary text-white'
                    : 'bg-surface-muted text-text-primary hover:bg-surface-muted/70'
                }`}
              >
                {t(`applications.forJob.group.${value}`)}
              </button>
            ))}
          </div>

          {filteredApplications.length === 0 ? (
            <EmptyState
              title={t('applications.forJob.groupEmpty', { group: t(`applications.forJob.group.${filter}`) })}
              description={t('applications.forJob.tryAnotherFilter')}
            />
          ) : (
            <div className="flex flex-col gap-4">
              {filteredApplications.map((application) => (
                <ApplicantCard key={application.id} application={application} jobId={id ?? ''} />
              ))}
            </div>
          )}
        </>
      )}
    </PageContainer>
  )
}
