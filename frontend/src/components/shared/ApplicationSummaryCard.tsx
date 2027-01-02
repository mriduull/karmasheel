import { displayNumber } from '@/i18n/digits'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { isTerminalStatus } from '@/lib/applicationTransitions'
import type { Application } from '@/types/application'

/** Dashboard summary — computed entirely from `GET /api/applications/`'s
 * own array (count, and how many are still in progress); no separate
 * summary endpoint exists, and no count is invented beyond what's
 * directly derivable from that response. */
export function ApplicationSummaryCard({ applications }: { applications: Application[] }) {
  const { t } = useTranslation()
  if (applications.length === 0) {
    return (
      <div className="rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card">
        <p className="text-base text-text-secondary">{t('applications.summary.none')}</p>
        <Link
          to="/jobs"
          className="mt-2 inline-block font-semibold text-brand-primary hover:underline"
        >
          {t('applications.summary.browse')}
        </Link>
      </div>
    )
  }

  const activeCount = applications.filter((application) => !isTerminalStatus(application.status)).length

  return (
    <div className="rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card">
      <p className="text-2xl font-semibold text-text-primary">{displayNumber(t, applications.length)}</p>
      <p className="text-base text-text-secondary">
        {t('applications.summary.total', { count: applications.length })}
        {activeCount > 0 && ` · ${t('applications.summary.inProgress', { count: activeCount })}`}
      </p>
      <Link
        to="/worker/applications"
        className="mt-2 inline-block font-semibold text-brand-primary hover:underline"
      >
        {t('applications.summary.viewAll')}
      </Link>
    </div>
  )
}
