import { useTranslation } from 'react-i18next'
import { StatusBadge } from '@/components/primitives/StatusBadge'
import type { EmployerVerificationStatus } from '@/hooks/useEmployerVerificationStatus'

const STATUS_TONE: Record<EmployerVerificationStatus, 'success' | 'warning' | 'danger' | 'neutral'> = {
  VERIFIED: 'success',
  PENDING: 'warning',
  UNVERIFIED: 'neutral',
  REJECTED: 'danger',
}

/** `PublicJobPostSerializer.employer_verification_status` /
 * `EmployerProfile.VerificationStatus`, rendered as a badge — same status
 * vocabulary and tones used again once the employer-facing profile screen
 * exists (Phase F3). */
export function EmployerVerificationBadge({ status }: { status: EmployerVerificationStatus }) {
  const { t } = useTranslation()
  return <StatusBadge tone={STATUS_TONE[status]}>{t(`match.employerVerification.${status}`)}</StatusBadge>
}
