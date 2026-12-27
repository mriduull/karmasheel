import { useTranslation } from 'react-i18next'
import type { EmployerCommute } from '@/types/commute'

interface EmployerCommuteLabelProps {
  commute?: EmployerCommute
}

/** What a worker chose to tell this employer about travelling to this job. It is not a
 * measured distance. "Not confirmed" must look neutral: it does not mean that the worker
 * cannot come. Nothing is shown if the API sends nothing or something new. */
export function EmployerCommuteLabel({ commute }: EmployerCommuteLabelProps) {
  const { t } = useTranslation()
  if (commute === 'confirmed') {
    return <p className="text-sm font-semibold text-text-primary">{t('server.commute_confirmed')}</p>
  }
  if (commute === 'not_confirmed') {
    return <p className="text-sm text-text-secondary">{t('server.commute_not_confirmed')}</p>
  }
  return null
}
