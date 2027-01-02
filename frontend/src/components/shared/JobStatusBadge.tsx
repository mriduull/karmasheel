import { useTranslation } from 'react-i18next'
import { StatusBadge } from '@/components/primitives/StatusBadge'
import type { JobStatus } from '@/types/job'

/** Closed uses the muted "neutral" tone, never implying failure. */
export function JobStatusBadge({ status }: { status: JobStatus }) {
  const { t } = useTranslation()
  return (
    <StatusBadge tone={status === 'ACTIVE' ? 'success' : 'neutral'}>{t(`jobs.status.${status}`)}</StatusBadge>
  )
}
