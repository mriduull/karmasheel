import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { MapPin } from 'lucide-react'
import type { PublicJobPost } from '@/types/job'
import { EmployerVerificationBadge } from './EmployerVerificationBadge'
import { StoredText } from '@/components/primitives/StoredText'
import { useFormatters } from '@/lib/useFormatters'
import { textLanguage } from '@/i18n/language'
import { categoryName, subcategoryName } from '@/i18n/taxonomy'
import { addressText } from '@/lib/address'

interface JobCardProps {
  job: PublicJobPost
}

/**
 * `PublicJobPostSerializer` has no distance/distance_km field (that only
 * exists on the recommendation endpoints, Phase F4) — this card
 * deliberately never displays a distance figure, even though distance
 * *filtering* affects which jobs appear at all (see JobFilterPanel).
 */
export function JobCard({ job }: JobCardProps) {
  const { t } = useTranslation()
  const format = useFormatters()
  return (
    <Link
      to={`/jobs/${job.id}`}
      className="flex flex-col gap-2 rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card transition-colors hover:bg-surface-muted"
    >
      <div className="flex items-start justify-between gap-2">
        <h2 className="text-lg font-semibold text-text-primary" lang={textLanguage(job.title)}>
          {job.title}
        </h2>
        <EmployerVerificationBadge status={job.employer_verification_status} />
      </div>

      <p className="text-sm text-text-secondary" lang={textLanguage(categoryName(t, job))}>
        {categoryName(t, job)} · {subcategoryName(t, job)}
      </p>

      <p className="text-sm text-text-secondary" lang={textLanguage(job.employer_name)}>
        {job.employer_name}
      </p>

      <p className="flex items-center gap-1 text-sm text-text-secondary">
        <MapPin size={16} aria-hidden="true" />
        <StoredText>{addressText(t, job.address)}</StoredText>
      </p>

      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-sm font-semibold text-text-primary">
        <span>{format.wage(job.wage_type, job.wage_amount)}</span>
        <span>{format.workType(job.work_type)}</span>
      </div>
    </Link>
  )
}
