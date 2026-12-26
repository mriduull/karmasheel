import { useTranslation } from 'react-i18next'
import { EmployerVerificationBadge } from './EmployerVerificationBadge'
import type { EmployerVerificationStatus } from '@/hooks/useEmployerVerificationStatus'

const CONTAINER_CLASSES: Record<EmployerVerificationStatus, string> = {
  VERIFIED: 'bg-success-bg text-success-text',
  PENDING: 'bg-warning-bg text-warning-text',
  UNVERIFIED: 'bg-neutral-status-bg text-neutral-status-text',
  REJECTED: 'bg-danger-bg text-danger-text',
}

/**
 * Reused on the Employer Dashboard, Profile, and My Jobs screens so the
 * explanation is worded identically everywhere it appears. Always
 * explains that an administrator controls verification — never offers a
 * "request verification" action, since no such endpoint exists.
 */
export function VerificationStatusBanner({ status }: { status: EmployerVerificationStatus }) {
  const { t } = useTranslation()
  return (
    <div role="status" className={`rounded-md p-4 ${CONTAINER_CLASSES[status]}`}>
      <div className="mb-2">
        <EmployerVerificationBadge status={status} />
      </div>
      <p className="text-sm">{t(`profile.verification.${status}`)}</p>
    </div>
  )
}
