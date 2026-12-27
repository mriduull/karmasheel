import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ApplicationStatusChip } from './ApplicationStatusChip'
import { RateEngagementButton } from './RateEngagementButton'
import { canWorkerWithdraw } from '@/lib/applicationTransitions'
import { Button } from '@/components/primitives/Button'
import type { Application } from '@/types/application'
import { StoredText } from '@/components/primitives/StoredText'
import { useFormatters } from '@/lib/useFormatters'

interface ApplicationCardProps {
  application: Application
  onWithdraw: (application: Application) => void
}

/**
 * One application, in a card layout that works unchanged for both the
 * desktop "list of generously-spaced rows" and mobile "stacked cards"
 * presentations (no separate dense-table variant). Only shows
 * `job_title`/notes/status — `ApplicationSerializer` exposes no employer
 * name, contact info, or job address at all.
 */
export function ApplicationCard({ application, onWithdraw }: ApplicationCardProps) {
  const { t } = useTranslation()
  const format = useFormatters()
  return (
    <div className="flex flex-col gap-3 rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card sm:flex-row sm:items-start sm:justify-between">
      <div className="flex min-w-0 flex-col gap-1">
        <Link
          to={`/jobs/${application.job}`}
          className="text-lg font-semibold text-text-primary hover:underline"
        >
          <StoredText>{application.job_title}</StoredText>
        </Link>
        <p className="text-sm text-text-secondary">
          {t('applications.applied', { date: format.dateTime(application.created_at) })}
        </p>
        {application.worker_note && (
          <p className="text-sm text-text-secondary">
            {t('applications.yourNote', { note: application.worker_note })}
          </p>
        )}
        {application.employer_note && (
          <p className="text-sm text-text-secondary">
            {t('applications.employerNote', { note: application.employer_note })}
          </p>
        )}
      </div>

      <div className="flex shrink-0 flex-row items-center gap-2 sm:flex-col sm:items-end">
        <ApplicationStatusChip status={application.status} />
        {canWorkerWithdraw(application.status) && (
          <Button variant="secondary" onClick={() => onWithdraw(application)}>
            {t('applications.withdraw')}
          </Button>
        )}
        <RateEngagementButton application={application} viewerRole="WORKER" />
      </div>
    </div>
  )
}
