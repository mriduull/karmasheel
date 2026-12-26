import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Pencil, TrendingUp, Users, XCircle } from 'lucide-react'
import { useOwnerJob, ownerJobQueryKey } from '@/hooks/useOwnerJob'
import { MY_JOBS_QUERY_KEY } from '@/hooks/useMyJobs'
import { useEmployerVerificationStatus } from '@/hooks/useEmployerVerificationStatus'
import { updateJob } from '@/api/endpoints/jobs'
import { ApiError, failureMessage } from '@/api/errors'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonBlock } from '@/components/primitives/SkeletonBlock'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { EmptyState } from '@/components/primitives/EmptyState'
import { Button } from '@/components/primitives/Button'
import { SkillChipList } from '@/components/shared/SkillChipList'
import { CloseJobConfirmDialog } from '@/components/shared/CloseJobConfirmDialog'
import type { EmployerJobPost } from '@/types/job'
import type { LocalizedText } from '@/i18n/messages'
import { useFormatters } from '@/lib/useFormatters'
import { textLanguage } from '@/i18n/language'
import { categoryName, subcategoryName } from '@/i18n/taxonomy'
import { addressText } from '@/lib/address'
import { JobStatusBadge } from '@/components/shared/JobStatusBadge'

/**
 * Owner-only detail view — deliberately uses `fetchOwnerJob`
 * (`EmployerJobPost`, the `JobPostSerializer` shape), never the public
 * `fetchJobDetail`/`PublicJobPost` from Phase F1. No recommendations, no
 * reopen, no delete — closing is the only status-changing action, and
 * it's one-way (`JobPostSerializer.validate_status` rejects
 * `CLOSED -> ACTIVE`).
 */
export function EmployerJobDetail() {
  const { t } = useTranslation()
  const format = useFormatters()
  const { id } = useParams<{ id: string }>()
  const queryClient = useQueryClient()
  const jobQuery = useOwnerJob(id)
  const { status: verificationStatus } = useEmployerVerificationStatus()
  const [closeTarget, setCloseTarget] = useState<EmployerJobPost | null>(null)
  const [closeError, setCloseError] = useState<LocalizedText | null>(null)

  const closeMutation = useMutation({
    mutationFn: (job: EmployerJobPost) => updateJob(job.id, { status: 'CLOSED' }),
    onSuccess: (updated) => {
      queryClient.setQueryData(ownerJobQueryKey(updated.id), updated)
      void queryClient.invalidateQueries({ queryKey: MY_JOBS_QUERY_KEY })
      setCloseTarget(null)
      setCloseError(null)
    },
    onError: (error: unknown) => {
      void queryClient.invalidateQueries({ queryKey: ownerJobQueryKey(id ?? '') })
      setCloseError({ text: (t) => failureMessage(error, t) })
    },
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

    if (error instanceof ApiError && (error.status === 404 || error.status === 403)) {
      return (
        <PageContainer>
          <EmptyState
            title={error.status === 403 ? t('jobs.mine.notYoursTitle') : t('jobs.mine.notFoundTitle')}
            description={
              error.status === 403
                ? t('jobs.mine.notYoursBody')
                : t('jobs.mine.notFoundBody')
            }
            action={
              <Link to="/employer/jobs" className="font-semibold text-brand-primary hover:underline">
                {t('jobs.mine.back')}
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

  const isActive = job.status === 'ACTIVE'

  return (
    <PageContainer>
      <Link
        to="/employer/jobs"
        className="mb-4 inline-flex items-center gap-1 text-sm font-semibold text-text-secondary hover:text-text-primary"
      >
        <ArrowLeft size={16} aria-hidden="true" />
        {t('jobs.mine.back')}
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
            <DetailRow label={t('jobs.detail.workersNeeded')} value={String(job.number_of_workers_required)} />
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
              <DetailRow label={t('jobs.detail.applicationDeadline')} value={format.dateTime(job.application_deadline)} />
            )}
            <DetailRow label={t('jobs.detail.posted')} value={format.dateTime(job.created_at)} />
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

        <aside className="flex w-full shrink-0 flex-col gap-3 lg:w-64">
          <Link to={`/employer/jobs/${job.id}/applications`}>
            <Button variant="primary" className="w-full">
              <Users size={18} aria-hidden="true" />
              {t('jobs.mine.viewApplications')}
            </Button>
          </Link>

          <Link to={`/employer/jobs/${job.id}/candidates`}>
            <Button variant="secondary" className="w-full">
              <Users size={18} aria-hidden="true" />
              {t('jobs.mine.viewCandidates')}
            </Button>
          </Link>

          {verificationStatus === 'VERIFIED' ? (
            <Link to={`/employer/jobs/${job.id}/recommendations`}>
              <Button variant="secondary" className="w-full">
                <TrendingUp size={18} aria-hidden="true" />
                {t('jobs.mine.recommendedWorkers')}
              </Button>
            </Link>
          ) : (
            <p className="text-sm text-text-secondary">
              {t('jobs.mine.recommendedNeedsVerification')}
            </p>
          )}

          {/* Editing stays legal for a closed job (verified directly:
              `JobPostDetailView._update` has no active/closed check at
              all — only `validate_status` rejects the specific
              CLOSED -> ACTIVE transition, which the edit form never
              attempts to send). Only Close Job is gated on `isActive` —
              that action itself becomes illegal, and unavailable, once
              already closed. */}
          <Link to={`/employer/jobs/${job.id}/edit`}>
            <Button variant="secondary" className="w-full">
              <Pencil size={18} aria-hidden="true" />
              {t('jobs.mine.edit')}
            </Button>
          </Link>
          {isActive && (
            <Button variant="danger" className="w-full" onClick={() => setCloseTarget(job)}>
              <XCircle size={18} aria-hidden="true" />
              {t('jobs.mine.close')}
            </Button>
          )}
        </aside>
      </div>

      <CloseJobConfirmDialog
        job={closeTarget}
        isSubmitting={closeMutation.isPending}
        error={closeError?.text(t)}
        onConfirm={() => closeTarget && closeMutation.mutate(closeTarget)}
        onCancel={() => {
          setCloseTarget(null)
          setCloseError(null)
        }}
      />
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
