import { useTranslation } from 'react-i18next'
import { ApplicationStatusChip } from './ApplicationStatusChip'
import { ApplicationTransitionActions } from './ApplicationTransitionActions'
import { EmployerCommuteLabel } from './EmployerCommuteLabel'
import { RateEngagementButton } from './RateEngagementButton'
import type { Application } from '@/types/application'
import { StoredText } from '@/components/primitives/StoredText'
import { useFormatters } from '@/lib/useFormatters'

interface ApplicantCardProps {
  application: Application
  jobId: number | string
}

/**
 * One applicant, in a card layout that works unchanged for desktop rows
 * and mobile stacked cards. Only shows fields `ApplicationSerializer`
 * exposes: worker display name, notes, status and dates. No
 * employer-contact assumption, no link to a public Worker profile page
 * (none exists).
 */
export function ApplicantCard({ application, jobId }: ApplicantCardProps) {
  const { t } = useTranslation()
  const format = useFormatters()
  return (
    <div className="flex flex-col gap-3 rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card sm:flex-row sm:items-start sm:justify-between">
      <div className="flex min-w-0 flex-col gap-1">
        <p className="text-lg font-semibold text-text-primary">
          <StoredText>{application.worker_display_name || application.worker_username}</StoredText>
        </p>
        <p className="text-sm text-text-secondary">
          {t('applications.applied', { date: format.dateTime(application.created_at) })}
        </p>
        <EmployerCommuteLabel commute={application.commute} />
        {application.worker_note && (
          <p className="text-sm text-text-secondary">
            {t('applications.workerNote', { note: application.worker_note })}
          </p>
        )}
        {application.employer_note && (
          <p className="text-sm text-text-secondary">
            {t('applications.yourNote', { note: application.employer_note })}
          </p>
        )}
      </div>

      <div className="flex shrink-0 flex-col items-start gap-2 sm:items-end">
        <ApplicationStatusChip status={application.status} viewerRole="EMPLOYER" />
        <ApplicationTransitionActions application={application} jobId={jobId} />
        <RateEngagementButton application={application} viewerRole="EMPLOYER" />
      </div>
    </div>
  )
}
