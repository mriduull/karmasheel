import { useTranslation } from 'react-i18next'
import { failureMessage } from '@/api/errors'
import { useChangeCommuteConfirmation, useCommuteConfirmation } from '@/hooks/useCommuteConfirmation'
import { serverText } from '@/i18n/messages'
import { textLanguage } from '@/i18n/language'
import { addressText } from '@/lib/address'
import { useFormatters } from '@/lib/useFormatters'
import { useAuthStore } from '@/state/authStore'
import { Button } from '@/components/primitives/Button'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'

/**
 * Lets a worker tell the employer of one job that they can travel there. It is voluntary
 * and has nothing to do with applying, with the consent for road distances or with a
 * distance, so none of these is mentioned or changed here.
 */
export function CommuteConfirmationPanel({ jobId }: { jobId: number }) {
  const { t } = useTranslation()
  const format = useFormatters()
  const isWorker = useAuthStore((state) => state.user?.role === 'WORKER')
  const query = useCommuteConfirmation(jobId, { enabled: isWorker })
  const change = useChangeCommuteConfirmation(jobId)

  if (!isWorker || (!query.data && !query.isError)) return null

  const state = query.data
  const isConfirmed = state?.commute === 'confirmed'
  // The last state was read, but not read again since. Its workplace may be an old one.
  const isOutdated = query.isError && state !== undefined
  // Nothing to decide for a job that is closed and was never confirmed.
  if (state && !state.can_confirm && !isConfirmed && !state.workplace_changed && !change.isError) return null

  // While the state is read again, an old workplace must not be confirmed.
  const isBusy = change.isPending || query.isFetching
  const workplace = state?.can_confirm && !isConfirmed && !isOutdated ? state.workplace : null

  return (
    <section className="rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card">
      <h2 className="text-lg font-semibold text-text-primary">{t('commute.confirmation.title')}</h2>

      {query.isError && (
        <div className="mt-2">
          <ErrorBanner
            message={isOutdated ? t('commute.confirmation.unavailable') : failureMessage(query.error, t)}
            onRetry={() => query.refetch()}
          />
        </div>
      )}

      {state && (
        <div className="mt-2 flex flex-col gap-3 text-sm text-text-secondary">
          {!isOutdated && (
            <p role="status" className="font-medium text-text-primary">
              {serverText(t, state.message, state.message_code)}
            </p>
          )}
          {!isOutdated && isConfirmed && state.confirmed_at && (
            <p>{t('commute.confirmation.confirmedAt', { date: format.dateTime(state.confirmed_at) })}</p>
          )}
          {!isOutdated && state.workplace && (
            <div>
              <p>{t('commute.confirmation.workplace')}</p>
              {state.employer_name && (
                <p className="font-semibold text-text-primary" lang={textLanguage(state.employer_name)}>
                  {state.employer_name}
                </p>
              )}
              <p className="text-text-primary" lang={textLanguage(addressText(t, state.workplace.address))}>
                {addressText(t, state.workplace.address)}
              </p>
            </div>
          )}
          {(workplace || isConfirmed) && <p>{serverText(t, state.notice, state.notice_code)}</p>}
          {change.isError && <ErrorBanner message={failureMessage(change.error, t)} />}
          {workplace && (
            <Button variant="secondary" isLoading={isBusy} onClick={() => change.mutate(workplace)}>
              {t('server.commute_confirm_action')}
            </Button>
          )}
          {/* Withdrawing needs no workplace, so it stays possible. */}
          {isConfirmed && (
            <Button variant="secondary" isLoading={isBusy} onClick={() => change.mutate(null)}>
              {t('server.commute_withdraw_action')}
            </Button>
          )}
        </div>
      )}
    </section>
  )
}
