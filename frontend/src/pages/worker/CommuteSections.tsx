import { useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { grantCommuteConsent, updateWorkerProfile, withdrawCommuteConsent } from '@/api/endpoints/profiles'
import { failureMessage } from '@/api/errors'
import { COMMUTE_CONSENT_QUERY_KEY, consentBasis, isSuperseded, useCommuteConsent } from '@/hooks/useCommuteConsent'
import { useForgetMatches } from '@/hooks/useForgetMatches'
import { WORKER_PROFILE_QUERY_KEY } from '@/hooks/useWorkerProfile'
import { serverText, type LocalizedText } from '@/i18n/messages'
import { isTransportMode } from '@/lib/commute'
import { isSamePlace, savedLocation } from '@/lib/savedLocation'
import { useFormatters } from '@/lib/useFormatters'
import { TRANSPORT_MODES, type CommuteConsent, type TransportPreference } from '@/types/commute'
import type { LocationValue } from '@/types/location'
import type { WorkerProfile } from '@/types/profile'
import { Button } from '@/components/primitives/Button'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { SkeletonBlock } from '@/components/primitives/SkeletonBlock'
import { LocationDetails } from '@/components/shared/LocationDetails'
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
 * from another place. Before it, the worker checks the saved location. That check
 * is for this one place: another one, or one that is not saved yet, needs a new check.
 */
export function CommuteConsentSection({
  profile,
  isLocationUnsaved,
}: {
  profile: WorkerProfile
  isLocationUnsaved: boolean
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const forgetMatches = useForgetMatches()
  const consentQuery = useCommuteConsent()
  const consent = consentQuery.data
  const saved = savedLocation(profile)
  const place = isLocationUnsaved ? null : saved
  // Saving another place ends the agreement. The new place and the ended consent can
  // arrive in either order, so the profile and revision that were agreed to are remembered, from
  // the moment the agreement is sent.
  const [agreedRevision, setAgreedRevision] = useState<Revision | null>(null)
  const [hasMoved, setHasMoved] = useState(false)
  if (agreedRevision && !isSameRevision(agreedRevision, profile)) {
    setAgreedRevision(null)
    setHasMoved(true)
  } else if (consent?.granted && !hasMoved && !agreedRevision && saved) {
    setAgreedRevision(profile)
  }
  const isGranted = consent?.granted === true && !hasMoved
  const [checked, setChecked] = useState<CheckedPlace | null>(null)
  if (checked && !(isSameRevision(checked.revision, profile) && isSamePlace(checked.place, place))) setChecked(null)
  const change = useMutation({
    // The version and the place that were on the page, or null to withdraw.
    mutationFn: (agreed: (CheckedPlace & { version: number }) | null) =>
      agreed === null ? withdrawCommuteConsent() : grantCommuteConsent(agreed.version, agreed.place, agreed.revision),
    onMutate: async (agreed) => {
      const sentWith = consentBasis(queryClient)
      if (agreed) setAgreedRevision(agreed.revision)
      // An older reading must not replace the answer.
      await queryClient.cancelQueries({ queryKey: COMMUTE_CONSENT_QUERY_KEY })
      return sentWith
    },
    onSuccess: async (consent, _agreed, sentWith) => {
      if (isSuperseded(queryClient, sentWith)) {
        // The answer is not used. What the server says now decides, also about the marker.
        const { profile } = consentBasis(queryClient)
        await queryClient.invalidateQueries({ queryKey: COMMUTE_CONSENT_QUERY_KEY })
        const isCurrent = !isSuperseded(queryClient, { ...consentBasis(queryClient), profile })
        if (!isCurrent || !queryClient.getQueryData<CommuteConsent>(COMMUTE_CONSENT_QUERY_KEY)?.granted) return
      } else {
        queryClient.setQueryData(COMMUTE_CONSENT_QUERY_KEY, consent)
      }
      setAgreedRevision(null)
      setHasMoved(false)
    },
    // After "the notice has changed" or "your location has changed", this loads the new
    // one. The worker checks and decides again.
    onError: () => {
      setAgreedRevision(null)
      void queryClient.invalidateQueries({ queryKey: COMMUTE_CONSENT_QUERY_KEY })
      void queryClient.invalidateQueries({ queryKey: WORKER_PROFILE_QUERY_KEY, exact: true })
    },
    onSettled: () => {
      setChecked(null)
      forgetMatches()
    },
  })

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
            <ConsentStatus consent={consent} hasMoved={hasMoved} />
            {(isGranted ? saved : place) === null && (
              <p className="text-sm text-text-secondary">{t('commute.consent.needsLocation')}</p>
            )}
            {isGranted && profile.transport_preference === 'unspecified' && (
              <p className="text-sm text-text-secondary">{t('commute.consent.needsMode')}</p>
            )}
            <p id="commute-consent-notice" className="whitespace-pre-line rounded-md bg-surface-muted p-3 text-sm text-text-primary">
              {serverText(t, consent.notice, consent.notice_code)}
            </p>
            <p className="text-sm text-text-secondary">{t('commute.consent.other')}</p>
            {!isGranted && place && (
              <div className="flex flex-col gap-2 rounded-md border border-text-secondary/20 p-3">
                <p id="commute-consent-review" className="text-sm font-medium text-text-primary">
                  {t('commute.consent.reviewNotice')}
                </p>
                <LocationDetails value={place} />
                <label className="flex min-h-touch items-center gap-2 text-base text-text-primary">
                  <input
                    type="checkbox"
                    checked={checked !== null}
                    disabled={change.isPending}
                    aria-describedby="commute-consent-review"
                    onChange={(event) => setChecked(event.target.checked ? { place, revision: profile } : null)}
                    className="h-5 w-5 shrink-0"
                  />
                  {t('commute.consent.reviewed')}
                </label>
              </div>
            )}
            {change.isError && <ErrorBanner message={failureMessage(change.error, t)} />}
            <div className="flex flex-wrap gap-3">
              {!isGranted && (
                <Button
                  variant="primary"
                  isLoading={change.isPending || consentQuery.isFetching}
                  disabled={checked === null}
                  aria-describedby="commute-consent-notice"
                  onClick={() =>
                    checked && change.mutate({ version: consent.current_policy_version, ...checked })
                  }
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

/** The count starts again when a profile is deleted and made again, so it needs the id. */
type Revision = Pick<WorkerProfile, 'id' | 'location_revision'>
const isSameRevision = (one: Revision, other: Revision) =>
  one.id === other.id && one.location_revision === other.location_revision

/** The saved place that the worker has checked, and the revision it had then. */
type CheckedPlace = { place: LocationValue; revision: Revision }

/** Also true for an agreement to an earlier notice, which does not count any more. */
const hasAgreement = (consent: CommuteConsent) => consent.granted_at !== null && consent.withdrawn_at === null

function ConsentStatus({ consent, hasMoved }: { consent: CommuteConsent; hasMoved: boolean }) {
  const { t } = useTranslation()
  const format = useFormatters()
  let status: string = t('commute.consent.statusOff')
  if (hasMoved) {
    status = t('server.commute_consent_location_changed')
  } else if (consent.granted && consent.granted_at) {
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
