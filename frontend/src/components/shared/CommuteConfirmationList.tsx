import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { failureMessage } from '@/api/errors'
import { useChangeCommuteConfirmation, useCommuteConfirmations } from '@/hooks/useCommuteConfirmation'
import { serverText } from '@/i18n/messages'
import { textLanguage } from '@/i18n/language'
import { useFormatters } from '@/lib/useFormatters'
import type { CommuteConfirmation } from '@/types/commute'
import { Button } from '@/components/primitives/Button'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { StoredText } from '@/components/primitives/StoredText'

/** All confirmations of the worker. A job can be closed or have no application, and then
 * this is the only place to withdraw. */
export function CommuteConfirmationList() {
  const { t } = useTranslation()
  const query = useCommuteConfirmations()

  if (query.isError) {
    return (
      <section className="mt-8">
        <h2 className="mb-3 text-lg font-semibold text-text-primary">{t('commute.confirmation.listTitle')}</h2>
        <ErrorBanner message={failureMessage(query.error, t)} onRetry={() => query.refetch()} />
      </section>
    )
  }
  if (!query.data?.length) return null

  return (
    <section className="mt-8">
      <h2 className="mb-1 text-lg font-semibold text-text-primary">{t('commute.confirmation.listTitle')}</h2>
      <p className="mb-3 text-sm text-text-secondary">{t('commute.confirmation.listHint')}</p>
      <ul className="flex flex-col gap-3">
        {query.data.map((confirmation) => (
          <ConfirmationRow key={confirmation.job} confirmation={confirmation} />
        ))}
      </ul>
    </section>
  )
}

function ConfirmationRow({ confirmation }: { confirmation: CommuteConfirmation }) {
  const { t } = useTranslation()
  const format = useFormatters()
  const change = useChangeCommuteConfirmation(confirmation.job)
  const { job, job_title: title, employer_name: employer, confirmed_at: confirmedAt } = confirmation
  const isConfirmed = confirmation.commute === 'confirmed'

  return (
    <li className="flex flex-col gap-2 rounded-md border border-text-secondary/10 bg-surface p-4 text-sm text-text-secondary shadow-card">
      <p className="text-base font-semibold text-text-primary">
        <StoredText>{title}</StoredText>
      </p>
      {employer && <p lang={textLanguage(employer)}>{employer}</p>}
      <p>{serverText(t, confirmation.message, confirmation.message_code)}</p>
      {isConfirmed && confirmedAt && (
        <p>{t('commute.confirmation.confirmedAt', { date: format.dateTime(confirmedAt) })}</p>
      )}
      {change.isError && <ErrorBanner message={failureMessage(change.error, t)} />}
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="secondary" isLoading={change.isPending} onClick={() => change.mutate(null)}>
          {t('server.commute_withdraw_action')}
        </Button>
        {confirmation.can_confirm && !isConfirmed && (
          <Link to={`/jobs/${job}`} className="font-semibold text-brand-primary hover:underline">
            {t('commute.confirmation.checkAgain')}
          </Link>
        )}
      </div>
    </li>
  )
}
