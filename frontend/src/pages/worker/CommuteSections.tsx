import { useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { grantCommuteConsent, updateWorkerProfile, withdrawCommuteConsent } from '@/api/endpoints/profiles'
import { failureMessage } from '@/api/errors'
import { COMMUTE_CONSENT_QUERY_KEY, useCommuteConsent } from '@/hooks/useCommuteConsent'
import { useForgetMatches } from '@/hooks/useForgetMatches'
import { WORKER_PROFILE_QUERY_KEY } from '@/hooks/useWorkerProfile'
import { serverText, type LocalizedText } from '@/i18n/messages'
import { isTransportMode } from '@/lib/commute'
import { useFormatters } from '@/lib/useFormatters'
import { TRANSPORT_MODES, type CommuteConsent, type TransportPreference } from '@/types/commute'
import type { WorkerProfile } from '@/types/profile'
import { Button } from '@/components/primitives/Button'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { SkeletonBlock } from '@/components/primitives/SkeletonBlock'
import { ProfileSection } from '@/components/shared/ProfileSection'

/** How the worker travels. Saving it sends only this one field. */
export function TransportSection({ profile }: { profile: WorkerProfile }) {
  const { t } = useTranslation()
  const id = useId()
  const queryClient = useQueryClient()
  const forgetMatches = useForgetMatches()
  const [preference, setPreference] = useState<TransportPreference>(profile.transport_preference)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isSaved, setIsSaved] = useState(false)
  const [error, setError] = useState<LocalizedText | null>(null)

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setError(null)
    setIsSaved(false)
    setIsSubmitting(true)
    try {
      const updated = await updateWorkerProfile({ transport_preference: preference })
      queryClient.setQueryData(WORKER_PROFILE_QUERY_KEY, updated)
      setIsSaved(true)
    } catch (failure) {
      setError({ text: (t) => failureMessage(failure, t) })
    } finally {
      forgetMatches()
      setIsSubmitting(false)
    }
  }

  return (
    <ProfileSection
      title={t('commute.settings.title')}
      description={t('commute.settings.hint')}
      onSubmit={handleSubmit}
      isSubmitting={isSubmitting}
      isSaved={isSaved}
      error={error?.text(t) ?? null}
    >
      <div className="flex flex-col gap-1">
        <label htmlFor={id} className="text-base font-semibold text-text-primary">
          {t('commute.settings.label')}
        </label>
        <select
          id={id}
          value={preference}
          onChange={(event) => {
            setPreference(isTransportMode(event.target.value) ? event.target.value : 'unspecified')
            setIsSaved(false)
          }}
          className="min-h-touch rounded-sm border border-text-secondary/30 bg-surface px-3 text-base text-text-primary focus:border-brand-primary"
        >
          <option value="unspecified">{t('commute.settings.none')}</option>
          {TRANSPORT_MODES.map((mode) => (
            <option key={mode} value={mode}>
              {t(`commute.mode.${mode}`)}
            </option>
          ))}
        </select>
        {preference === 'transit' && (
          <p className="text-sm text-text-secondary">{t('server.commute_state_mode_unsupported')}</p>
        )}
      </div>
    </ProfileSection>
  )
}

/**
 * The permission for road distances from the saved location. Only the button beside the
 * notice gives it: never saving a location or a way of travelling, and never a search
 * from another place.
 */
export function CommuteConsentSection({ profile }: { profile: WorkerProfile }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const forgetMatches = useForgetMatches()
  const consentQuery = useCommuteConsent()
  const change = useMutation({
    // The version that was on the page, or null to withdraw.
    mutationFn: (version: number | null) =>
      version === null ? withdrawCommuteConsent() : grantCommuteConsent(version),
    onSuccess: (consent) => queryClient.setQueryData(COMMUTE_CONSENT_QUERY_KEY, consent),
    // After "the notice has changed", this loads the new one. The worker decides again.
    onError: () => queryClient.invalidateQueries({ queryKey: COMMUTE_CONSENT_QUERY_KEY }),
    onSettled: forgetMatches,
  })
  const consent = consentQuery.data

  return (
    <section className="rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card sm:p-6">
      <h2 className="text-lg font-semibold text-text-primary">{t('commute.consent.title')}</h2>

      <div className="mt-4 flex flex-col gap-4">
        {consentQuery.isLoading && <SkeletonBlock className="h-24 w-full" />}
        {consentQuery.isError && (
          <ErrorBanner message={failureMessage(consentQuery.error, t)} onRetry={() => consentQuery.refetch()} />
        )}
        {consent && (
          <>
            <ConsentStatus consent={consent} />
            {consent.granted && (profile.latitude === null || profile.longitude === null) && (
              <p className="text-sm text-text-secondary">{t('commute.consent.needsLocation')}</p>
            )}
            {consent.granted && profile.transport_preference === 'unspecified' && (
              <p className="text-sm text-text-secondary">{t('commute.consent.needsMode')}</p>
            )}
            <p id="commute-consent-notice" className="rounded-md bg-surface-muted p-3 text-sm text-text-primary">
              {serverText(t, consent.notice, consent.notice_code)}
            </p>
            <p className="text-sm text-text-secondary">{t('commute.consent.other')}</p>
            {change.isError && <ErrorBanner message={failureMessage(change.error, t)} />}
            <div className="flex flex-wrap gap-3">
              {!consent.granted && (
                <Button
                  variant="primary"
                  isLoading={change.isPending || consentQuery.isFetching}
                  aria-describedby="commute-consent-notice"
                  onClick={() => change.mutate(consent.current_policy_version)}
                >
                  {t('commute.consent.agree')}
                </Button>
              )}
              {hasAgreement(consent) && (
                <Button variant="secondary" isLoading={change.isPending} onClick={() => change.mutate(null)}>
                  {t('commute.consent.withdraw')}
                </Button>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  )
}

/** Also true for an agreement to an earlier notice, which does not count any more. */
const hasAgreement = (consent: CommuteConsent) => consent.granted_at !== null && consent.withdrawn_at === null

function ConsentStatus({ consent }: { consent: CommuteConsent }) {
  const { t } = useTranslation()
  const format = useFormatters()
  let status: string = t('commute.consent.statusOff')
  if (consent.granted && consent.granted_at) {
    status = t('commute.consent.statusOn', { date: format.dateTime(consent.granted_at) })
  } else if (consent.withdrawn_at) {
    status = t('commute.consent.statusWithdrawn', { date: format.dateTime(consent.withdrawn_at) })
  } else if (hasAgreement(consent)) {
    status = t('commute.consent.statusOutdated')
  }
  return (
    <p role="status" className="text-base font-medium text-text-primary">
      {status}
    </p>
  )
}
