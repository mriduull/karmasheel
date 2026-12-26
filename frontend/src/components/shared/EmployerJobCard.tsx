import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { MapPin } from 'lucide-react'
import type { EmployerJobPost } from '@/types/job'
import { StoredText } from '@/components/primitives/StoredText'
import { useFormatters } from '@/lib/useFormatters'
import { textLanguage } from '@/i18n/language'
import { categoryName, subcategoryName } from '@/i18n/taxonomy'
import { addressText } from '@/lib/address'
import { JobStatusBadge } from '@/components/shared/JobStatusBadge'

interface EmployerJobCardProps {
  job: EmployerJobPost
}

/** One row/card in My Jobs — links to the owner Job Detail page. Closed
 * is shown in a muted "neutral" tone (`JobStatusBadge`). */
export function EmployerJobCard({ job }: EmployerJobCardProps) {
  const { t } = useTranslation()
  const format = useFormatters()
  return (
    <Link
      to={`/employer/jobs/${job.id}`}
      className="flex flex-col gap-2 rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card transition-colors hover:bg-surface-muted"
    >
      <div className="flex items-start justify-between gap-2">
        <h2 className="text-lg font-semibold text-text-primary" lang={textLanguage(job.title)}>
          {job.title}
        </h2>
        <JobStatusBadge status={job.status} />
      </div>

      <p className="text-sm text-text-secondary" lang={textLanguage(categoryName(t, job))}>
        {categoryName(t, job)} · {subcategoryName(t, job)}
      </p>

      <p className="flex items-center gap-1 text-sm text-text-secondary">
        <MapPin size={16} aria-hidden="true" />
        <StoredText>{addressText(t, job.address)}</StoredText>
      </p>

      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-sm font-semibold text-text-primary">
        <span>{format.wage(job.wage_type, job.wage_amount)}</span>
        <span>{format.workType(job.work_type)}</span>
      </div>

      <p className="text-sm text-text-secondary">
        {t('jobs.posted', { date: format.dateTime(job.created_at) })}
        {job.application_deadline &&
          ` · ${t('jobs.deadline', { date: format.dateTime(job.application_deadline) })}`}
      </p>
    </Link>
  )
}
