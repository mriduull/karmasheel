import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { fetchJobDetail } from '@/api/endpoints/jobs'
import { ApiError, failureMessage } from '@/api/errors'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonBlock } from '@/components/primitives/SkeletonBlock'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { EmptyState } from '@/components/primitives/EmptyState'
import { EmployerVerificationBadge } from '@/components/shared/EmployerVerificationBadge'
import { SkillChipList } from '@/components/shared/SkillChipList'
import { ApplyPanel } from '@/components/shared/ApplyPanel'
import { CommuteConfirmationPanel } from '@/components/shared/CommuteConfirmationPanel'
import { useFormatters } from '@/lib/useFormatters'
import { textLanguage } from '@/i18n/language'
import { categoryName, subcategoryName } from '@/i18n/taxonomy'
import { addressText } from '@/lib/address'
import { JobStatusBadge } from '@/components/shared/JobStatusBadge'

export function JobDetail() {
  const { t } = useTranslation()
  const format = useFormatters()
  const { id } = useParams<{ id: string }>()

  const jobQuery = useQuery({
    queryKey: ['job', id],
    queryFn: () => fetchJobDetail(id as string),
    enabled: Boolean(id),
    retry: false,
  })

  if (jobQuery.isLoading) {
    return (
      <PageContainer>
        <div className="flex flex-col gap-4">
          <SkeletonBlock className="h-8 w-2/3" />
          <SkeletonBlock className="h-4 w-1/3" />
          <SkeletonBlock className="h-40 w-full" />
        </div>
      </PageContainer>
    )
  }

  if (jobQuery.isError) {
    const error = jobQuery.error

    if (error instanceof ApiError && error.status === 404) {
      return (
        <PageContainer>
          <EmptyState
            title={t('jobs.detail.unavailableTitle')}
            description={t('jobs.detail.unavailableBody')}
            action={
              <Link to="/jobs" className="font-semibold text-brand-primary hover:underline">
                {t('jobs.detail.back')}
              </Link>
            }
          />
        </PageContainer>
      )
    }

    return (
      <PageContainer>
        <ErrorBanner
          message={failureMessage(error, t)}
          onRetry={() => jobQuery.refetch()}
        />
      </PageContainer>
    )
  }

  const job = jobQuery.data
  if (!job) return null

  return (
    <PageContainer>
      <Link
        to="/jobs"
        className="mb-4 inline-flex items-center gap-1 text-sm font-semibold text-text-secondary hover:text-text-primary"
      >
        <ArrowLeft size={16} aria-hidden="true" />
        {t('jobs.detail.back')}
      </Link>

      <div className="flex flex-col gap-6 lg:flex-row">
        <div className="flex-1">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <h1 className="text-2xl font-semibold text-text-primary" lang={textLanguage(job.title)}>
              {job.title}
            </h1>
            <JobStatusBadge status={job.status} />
          </div>
          <p className="mt-1 text-base text-text-secondary" lang={textLanguage(categoryName(t, job))}>
            {categoryName(t, job)} · {subcategoryName(t, job)}
          </p>

          <section className="mt-6">
            <h2 className="mb-2 text-lg font-semibold text-text-primary">{t('jobs.detail.description')}</h2>
            <p className="whitespace-pre-line text-base text-text-primary" lang={textLanguage(job.description)}>
              {job.description}
            </p>
          </section>

          <dl className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2">
            <DetailRow label={t('jobs.detail.wage')} value={format.wage(job.wage_type, job.wage_amount)} />
            <DetailRow label={t('match.workType')} value={format.workType(job.work_type)} />
            <DetailRow label={t('jobs.detail.location')} value={addressText(t, job.address)} />
            <DetailRow
              label={t('jobs.detail.requiredExperience')}
              value={
                job.required_experience_years > 0
                  ? t('jobs.years', { count: job.required_experience_years })
                  : t('jobs.noExperienceNeeded')
              }
            />
            <DetailRow
              label={t('jobs.detail.workersNeeded')}
              value={String(job.number_of_workers_required)}
            />
            {job.scheduled_datetime && (
              <DetailRow label={t('jobs.detail.scheduledFor')} value={format.dateTime(job.scheduled_datetime)} />
            )}
            {job.duration_days !== null && (
              <DetailRow
                label={t('jobs.detail.expectedDuration')}
                value={t('jobs.days', { count: job.duration_days })}
              />
            )}
            {job.application_deadline && (
              <DetailRow
                label={t('jobs.detail.applicationDeadline')}
                value={format.dateTime(job.application_deadline)}
              />
            )}
          </dl>

          <section className="mt-6">
            <h2 className="mb-2 text-lg font-semibold text-text-primary">{t('jobs.detail.requiredSkills')}</h2>
            <SkillChipList skills={job.required_skills} />
          </section>

          <section className="mt-6">
            <h2 className="mb-2 text-lg font-semibold text-text-primary">{t('jobs.detail.preferredSkills')}</h2>
            <SkillChipList skills={job.preferred_skills} />
          </section>
        </div>

        <aside className="flex w-full shrink-0 flex-col gap-4 lg:w-72">
          <div className="rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card">
            <h2 className="mb-2 text-lg font-semibold text-text-primary" lang={textLanguage(job.employer_name)}>
              {job.employer_name}
            </h2>
            <EmployerVerificationBadge status={job.employer_verification_status} />

            <ApplyPanel job={job} />
          </div>
          <CommuteConfirmationPanel key={job.id} jobId={job.id} />
        </aside>
      </div>
    </PageContainer>
  )
}

function DetailRow({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-sm text-text-secondary">{label}</dt>
      <dd className="text-base font-semibold text-text-primary" lang={textLanguage(value)}>
        {value}
      </dd>
    </div>
  )
}
