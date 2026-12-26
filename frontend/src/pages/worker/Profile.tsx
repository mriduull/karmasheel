import { useEffect, useId, useMemo, useRef, useState, type FormEvent } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { useQueryClient } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { updateWorkerProfile } from '@/api/endpoints/profiles'
import { includesSkill, withoutSkills } from '@/lib/skillNames'
import { ApiError, toBannerMessage, toFieldErrors } from '@/api/errors'
import { useWorkerProfile, WORKER_PROFILE_QUERY_KEY } from '@/hooks/useWorkerProfile'
import { WORKER_JOB_RECOMMENDATIONS_QUERY_KEY } from '@/hooks/useWorkerJobRecommendations'
import { OPPORTUNITY_ADVISORY_QUERY_KEY } from '@/hooks/useOpportunityAdvisory'
import {
  workerAvailabilitySchema,
  skillPhraseKey,
  workerBasicsSchema,
  type WorkerAvailabilityFormValues,
  type WorkerBasicsFormValues,
} from '@/validation/workerProfile'
import type {
  WorkerProfile,
  WorkerProfileUpdatePayload,
  WorkerSkillMatch,
} from '@/types/profile'
import type { SkillTagSummary } from '@/types/skill'
import type { LocationValue } from '@/types/location'
import { PageContainer } from '@/components/primitives/PageContainer'
import { Button } from '@/components/primitives/Button'
import { TextField } from '@/components/primitives/TextField'
import { SkeletonCard } from '@/components/primitives/SkeletonCard'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { ProfileSection } from '@/components/shared/ProfileSection'
import { SkillChipInput, type SkillChipInputHandle } from '@/components/shared/SkillChipInput'
import { SubmittedReviewNotice, UnmatchedTermNotice } from '@/components/shared/UnmatchedTermNotice'
import { ManualSkillPicker } from '@/components/shared/ManualSkillPicker'
import { SkillMatchReview } from '@/components/shared/SkillMatchReview'
import { MAX_SKILL_PHRASES, SkillChoices, WorkerSkillSuggestions } from './WorkerSkillSuggestions'
import { LocationPicker } from '@/components/shared/LocationPicker'
import { ProfilePhotoUpload } from '@/components/shared/ProfilePhotoUpload'
import { NaturalLanguageSkillAssistant } from '@/components/shared/NaturalLanguageSkillAssistant'

/**
 * Four independently-PATCHable sections, matching the design spec's
 * progressive-disclosure pattern AND the verified backend behavior:
 * `WorkerProfileSerializer.update` is a true partial update — any field
 * left out of a given PATCH body is untouched, including `skill_input`
 * (only applied when that key is present at all). Confirmed by reading
 * `backend/profiles/serializers.py` and `backend/profiles/views.py`
 * directly, not assumed from the design spec.
 */
export function WorkerProfile() {
  const profileQuery = useWorkerProfile()

  return (
    <PageContainer>
      <h1 className="mb-6 text-2xl font-semibold text-text-primary">Worker Profile</h1>

      {profileQuery.isLoading && (
        <div className="flex flex-col gap-4">
          <SkeletonCard />
          <SkeletonCard />
          <SkeletonCard />
          <SkeletonCard />
        </div>
      )}

      {profileQuery.isError && (
        <ErrorBanner
          message={
            profileQuery.error instanceof ApiError
              ? toBannerMessage(profileQuery.error)
              : 'Something went wrong — please try again.'
          }
          onRetry={() => profileQuery.refetch()}
        />
      )}

      {profileQuery.isSuccess && (
        <div className="flex flex-col gap-6">
          <PhotoSection profile={profileQuery.data} />
          <BasicsSection profile={profileQuery.data} />
          <LocationSection profile={profileQuery.data} />
          <SkillsSection profile={profileQuery.data} />
          <AvailabilitySection profile={profileQuery.data} />
        </div>
      )}
    </PageContainer>
  )
}

function PhotoSection({ profile }: { profile: WorkerProfile }) {
  return (
    <section className="rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card sm:p-6">
      <h2 className="text-lg font-semibold text-text-primary">Profile photo</h2>
      <p className="mt-1 text-sm text-text-secondary">Shown on your profile and generated CV.</p>
      <div className="mt-4">
        <ProfilePhotoUpload currentPhotoUrl={profile.profile_photo_url} />
      </div>
    </section>
  )
}

function BasicsSection({ profile }: { profile: WorkerProfile }) {
  const queryClient = useQueryClient()
  const [isSaved, setIsSaved] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
    setError,
  } = useForm<WorkerBasicsFormValues>({
    resolver: zodResolver(workerBasicsSchema),
    defaultValues: {
      experience_years: String(profile.experience_years),
    },
  })

  const onSubmit = async (values: WorkerBasicsFormValues) => {
    setFormError(null)
    setIsSaved(false)

    try {
      const updated = await updateWorkerProfile({
        experience_years: Number(values.experience_years),
      })
      queryClient.setQueryData(WORKER_PROFILE_QUERY_KEY, updated)
      setIsSaved(true)
    } catch (error) {
      if (error instanceof ApiError) {
        const fieldErrors = toFieldErrors(error)
        if (fieldErrors) {
          for (const [field, message] of Object.entries(fieldErrors)) {
            setError(field as keyof WorkerBasicsFormValues, { type: 'server', message })
          }
        } else {
          setFormError(toBannerMessage(error))
        }
      } else {
        setFormError('Something went wrong — please try again.')
      }
    }
  }

  return (
    <ProfileSection
      title="Basics"
      description="Your address and experience."
      onSubmit={handleSubmit(onSubmit)}
      isSubmitting={isSubmitting}
      isSaved={isSaved}
      error={formError}
    >
      <TextField
        label="Years of experience"
        inputMode="numeric"
        error={errors.experience_years?.message}
        {...register('experience_years')}
      />
    </ProfileSection>
  )
}

function LocationSection({ profile }: { profile: WorkerProfile }) {
  const queryClient = useQueryClient()
  const [isSaved, setIsSaved] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  // Address now travels with latitude/longitude as one LocationPicker-owned
  // value (validation/workerProfile.ts) rather than a separate always-on
  // text field — see BasicsSection above, which no longer touches address.
  const [location, setLocation] = useState<LocationValue | null>(() =>
    profile.latitude !== null && profile.longitude !== null
      ? {
          address: profile.address,
          latitude: Number(profile.latitude),
          longitude: Number(profile.longitude),
          placeId: null,
        }
      : null,
  )

  // Kept in sync with the query cache (e.g. after a background refetch
  // elsewhere), not just the initial mount — same "always trust fresher
  // server data" convention Basics/Availability get via useForm's own
  // defaultValues re-derivation on remount.
  useEffect(() => {
    setLocation(
      profile.latitude !== null && profile.longitude !== null
        ? {
            address: profile.address,
            latitude: Number(profile.latitude),
            longitude: Number(profile.longitude),
            placeId: null,
          }
        : null,
    )
  }, [profile.address, profile.latitude, profile.longitude])

  const handleFormSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setFormError(null)
    setIsSaved(false)
    setIsSubmitting(true)

    // Clearing the picker clears the whole unit, address included — there
    // is no supported way to keep a typed address without coordinates once
    // it's owned by this section.
    const payload: WorkerProfileUpdatePayload = location
      ? { address: location.address, latitude: location.latitude, longitude: location.longitude }
      : { address: '', latitude: null, longitude: null }

    try {
      const updated = await updateWorkerProfile(payload)
      queryClient.setQueryData(WORKER_PROFILE_QUERY_KEY, updated)
      setIsSaved(true)
    } catch (error) {
      setFormError(
        error instanceof ApiError ? toBannerMessage(error) : 'Something went wrong — please try again.',
      )
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <ProfileSection
      title="Location"
      description="Optional — improves distance-based job matching. Never guessed from your address."
      onSubmit={handleFormSubmit}
      isSubmitting={isSubmitting}
      isSaved={isSaved}
      error={formError}
    >
      <LocationPicker
        label="Your usual work location"
        value={location}
        onChange={(value) => {
          setLocation(value)
          setIsSaved(false)
        }}
      />
    </ProfileSection>
  )
}

interface QueuedSkillReview {
  term: string
  match?: WorkerSkillMatch
}

const skillMatchKey = (match: WorkerSkillMatch) =>
  `${skillPhraseKey(match.input_term)}-${match.matched_skill?.id ?? 'unmatched'}`

const protectedSkillIdsFromResponse = (
  skills: SkillTagSummary[],
  matches: WorkerSkillMatch[],
) => {
  const unresolvedAutomaticIds = new Set(
    matches.flatMap((match) =>
      match.matched_skill &&
      match.method !== 'exact_name' &&
      !match.matched_skill_was_selected
        ? [match.matched_skill.id]
        : [],
    ),
  )
  const protectedMatchIds = new Set(
    matches.flatMap((match) =>
      match.matched_skill?.id &&
      (match.matched_skill_was_selected || match.method === 'exact_name')
        ? [match.matched_skill.id]
        : [],
    ),
  )

  return new Set(
    skills
      .filter(
        (skill) =>
          !unresolvedAutomaticIds.has(skill.id) || protectedMatchIds.has(skill.id),
      )
      .map((skill) => skill.id),
  )
}

function SkillsSection({ profile }: { profile: WorkerProfile }) {
  const queryClient = useQueryClient()
  const skillInputRef = useRef<SkillChipInputHandle>(null)
  const skillDecisionFocusRef = useRef<HTMLButtonElement>(null)
  const manualPickerId = useId()
  const [isSaved, setIsSaved] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  // Standardized skills are tracked by ID, separately from new free-text
  // phrases. Names are not globally unique, so category-picker choices must
  // never be round-tripped through name-only matching.
  const [skillInput, setSkillInput] = useState<string[]>([])
  // Confirmed ESCO labels without a local skill: saved for review, never matched automatically.
  const [escoLabels, setEscoLabels] = useState<string[]>([])
  // Suggested labels already recorded by a save on this page.
  const [sentEscoLabels, setSentEscoLabels] = useState<string[]>([])
  const [selectedSkills, setSelectedSkills] = useState<SkillTagSummary[]>(profile.skills)
  const [unmatchedTerms, setUnmatchedTerms] = useState<string[]>([])
  const [skillMatches, setSkillMatches] = useState<WorkerSkillMatch[]>(profile.skill_matches)
  const [protectedSkillIds, setProtectedSkillIds] = useState<Set<number>>(() =>
    protectedSkillIdsFromResponse(profile.skills, profile.skill_matches),
  )
  const [queuedReviews, setQueuedReviews] = useState<QueuedSkillReview[]>([])
  const [submittedReviewTerms, setSubmittedReviewTerms] = useState<string[]>([])
  const [showManualPicker, setShowManualPicker] = useState(false)
  const [expandedSkillId, setExpandedSkillId] = useState<number | null>(null)
  const [editNotice, setEditNotice] = useState<string | null>(null)
  const matchableSkills = useMemo(() => withoutSkills(skillInput, escoLabels), [escoLabels, skillInput])
  const matchableCount = matchableSkills.length
  const reviewableMatches = skillMatches.filter(
    (match) =>
      match.matched_skill !== null &&
      match.method !== 'exact_name',
  )

  const restoreSkillDecisionFocus = () => skillDecisionFocusRef.current?.focus()

  const dismissAcceptedMatch = (match: WorkerSkillMatch) => {
    const dismissedKey = skillMatchKey(match)
    setSkillMatches((current) =>
      current.filter((candidate) => skillMatchKey(candidate) !== dismissedKey),
    )
    queryClient.setQueryData<WorkerProfile>(WORKER_PROFILE_QUERY_KEY, (current) =>
      current
        ? {
            ...current,
            skill_matches: current.skill_matches.filter(
              (candidate) => skillMatchKey(candidate) !== dismissedKey,
            ),
          }
        : current,
    )
  }

  const markSkillsEdited = (next: string[]) => {
    setSkillInput(next)
    setEscoLabels((labels) => labels.filter((label) => includesSkill(next, label)))
    setIsSaved(false)
    setUnmatchedTerms([])
    setSubmittedReviewTerms([])
    setEditNotice(null)
  }

  const replaceAutomaticMatch = (
    match: WorkerSkillMatch,
    replacement: SkillTagSummary,
  ) => {
    const matchedSkill = match.matched_skill
    if (!matchedSkill) return

    const anotherInputUsesMatch =
      protectedSkillIds.has(matchedSkill.id) ||
      skillMatches.some(
        (candidate) =>
          candidate !== match && candidate.matched_skill?.id === matchedSkill.id,
      )
    setSelectedSkills((current) => {
      const withoutDisputedMatch = anotherInputUsesMatch
        ? current
        : current.filter((skill) => skill.id !== matchedSkill.id)
      return withoutDisputedMatch.some((skill) => skill.id === replacement.id)
        ? withoutDisputedMatch
        : [...withoutDisputedMatch, replacement]
    })
    setProtectedSkillIds((current) => {
      const updated = new Set(current)
      if (!anotherInputUsesMatch) updated.delete(matchedSkill.id)
      updated.add(replacement.id)
      return updated
    })
    setSkillMatches((current) => current.filter((candidate) => candidate !== match))
    setQueuedReviews((current) =>
      current.filter((queued) => skillPhraseKey(queued.term) !== skillPhraseKey(match.input_term)),
    )
    setUnmatchedTerms([])
    setSubmittedReviewTerms([])
    setShowManualPicker(false)
    setEditNotice(`${replacement.name} selected. Save this section to apply the change.`)
    setIsSaved(false)
    restoreSkillDecisionFocus()
  }

  const queueAutomaticMatchForReview = (match: WorkerSkillMatch) => {
    const matchedSkill = match.matched_skill
    if (!matchedSkill) return

    const anotherInputUsesMatch =
      protectedSkillIds.has(matchedSkill.id) ||
      skillMatches.some(
        (candidate) =>
          candidate !== match && candidate.matched_skill?.id === matchedSkill.id,
      )
    if (!anotherInputUsesMatch) {
      setSelectedSkills((current) => current.filter((skill) => skill.id !== matchedSkill.id))
      setProtectedSkillIds((current) => {
        const updated = new Set(current)
        updated.delete(matchedSkill.id)
        return updated
      })
    }

    setSkillMatches((current) => current.filter((candidate) => candidate !== match))
    setQueuedReviews((current) =>
      current.some((queued) => skillPhraseKey(queued.term) === skillPhraseKey(match.input_term))
        ? current
        : [...current, { term: match.input_term, match }],
    )
    setUnmatchedTerms([])
    setSubmittedReviewTerms([])
    setEditNotice(null)
    setIsSaved(false)
    restoreSkillDecisionFocus()
  }

  const selectSkill = (skill: SkillTagSummary, term?: string) => {
    if (term) {
      setSkillInput((current) => current.filter((phrase) => phrase !== term))
      const previous = reviewableMatches.find((match) => skillPhraseKey(match.input_term) === skillPhraseKey(term))
      if (previous) {
        replaceAutomaticMatch(previous, skill)
        return
      }
      setUnmatchedTerms((current) => current.filter((phrase) => phrase !== term))
      setQueuedReviews((current) => current.filter((queued) => skillPhraseKey(queued.term) !== skillPhraseKey(term)))
    }
    setSelectedSkills((current) =>
      current.some((candidate) => candidate.id === skill.id) ? current : [...current, skill],
    )
    setProtectedSkillIds((current) => new Set(current).add(skill.id))
    setIsSaved(false)
    setSubmittedReviewTerms([])
    setShowManualPicker(false)
    setEditNotice(`${skill.name} selected. Save this section to apply the change.`)
    restoreSkillDecisionFocus()
  }

  const rejectPreview = (term: string) => {
    markSkillsEdited(skillInput.filter((phrase) => phrase !== term))
    const previous = reviewableMatches.find((match) => skillPhraseKey(match.input_term) === skillPhraseKey(term))
    if (previous) {
      queueAutomaticMatchForReview(previous)
      return
    }
    setQueuedReviews((current) => current.some((queued) => skillPhraseKey(queued.term) === skillPhraseKey(term))
      ? current
      : [...current, { term }])
    restoreSkillDecisionFocus()
  }

  const cancelQueuedReview = (queued: QueuedSkillReview) => {
    setQueuedReviews((current) => current.filter((candidate) => candidate !== queued))
    const matchedSkill = queued.match?.matched_skill
    if (queued.match && matchedSkill) {
      setSelectedSkills((current) =>
        current.some((skill) => skill.id === matchedSkill.id) ? current : [...current, matchedSkill],
      )
      setProtectedSkillIds((current) => new Set(current).add(matchedSkill.id))
      dismissAcceptedMatch(queued.match)
      setEditNotice(`Review request for “${queued.term}” cancelled. The current match is kept.`)
    } else {
      setSkillInput((current) => current.some((term) => skillPhraseKey(term) === skillPhraseKey(queued.term))
        ? current
        : [...current, queued.term])
      setEditNotice(`Review request for “${queued.term}” cancelled. Choose a match or remove the phrase.`)
    }
    setFormError(null)
    restoreSkillDecisionFocus()
  }

  const handleFormSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setFormError(null)
    setIsSaved(false)

    const committedSkillInput = skillInputRef.current ? skillInputRef.current.commitDraft() : skillInput
    if (committedSkillInput === null) return

    // Re-submit undecided matches as their original phrases. Otherwise a
    // later save for an unrelated skill would silently turn every current
    // automatic match into an explicit selection and make its review card
    // disappear.
    const skillInputForSave = [
      ...reviewableMatches.map((match) => match.input_term),
      ...withoutSkills(committedSkillInput, escoLabels),
    ].filter(
      (phrase, index, phrases) =>
        phrases.findIndex(
          (candidate) => skillPhraseKey(candidate) === skillPhraseKey(phrase),
        ) === index,
    )
    const explicitSkillIds = selectedSkills
      .filter((skill) => protectedSkillIds.has(skill.id))
      .map((skill) => skill.id)
    const requestedReviewTerms = [
      ...queuedReviews.map((queued) => queued.term),
      ...committedSkillInput.filter((phrase) => includesSkill(escoLabels, phrase)),
    ]
    if (skillInputForSave.length > MAX_SKILL_PHRASES || requestedReviewTerms.length > MAX_SKILL_PHRASES) {
      setFormError(`Save up to ${MAX_SKILL_PHRASES} phrases and ${MAX_SKILL_PHRASES} review requests at once. Choose matches or remove extra entries first.`)
      return
    }
    const conflict = requestedReviewTerms.find((term) =>
      skillInputForSave.some((phrase) => skillPhraseKey(phrase) === skillPhraseKey(term)),
    )
    if (conflict) {
      setFormError(`“${conflict}” is already queued for review. Cancel that review or remove the duplicate phrase.`)
      return
    }

    setIsSubmitting(true)

    try {
      const updated = await updateWorkerProfile({
        skill_input: skillInputForSave,
        skill_ids: explicitSkillIds,
        ...(requestedReviewTerms.length > 0
          ? { skill_review_input: requestedReviewTerms }
          : {}),
      })
      queryClient.setQueryData(WORKER_PROFILE_QUERY_KEY, updated)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: WORKER_JOB_RECOMMENDATIONS_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: OPPORTUNITY_ADVISORY_QUERY_KEY }),
      ])
      const requestedReviewKeys = new Set(requestedReviewTerms.map(skillPhraseKey))
      setUnmatchedTerms(
        updated.unmatched_terms.filter((term) => !requestedReviewKeys.has(skillPhraseKey(term))),
      )
      setSubmittedReviewTerms(requestedReviewTerms)
      setSkillInput([])
      setEscoLabels([])
      setSentEscoLabels((sent) => [...sent, ...requestedReviewTerms.filter((term) => includesSkill(escoLabels, term))])
      setSelectedSkills(updated.skills)
      setSkillMatches(updated.skill_matches)
      setProtectedSkillIds(
        protectedSkillIdsFromResponse(updated.skills, updated.skill_matches),
      )
      setQueuedReviews([])
      setEditNotice(null)
      setIsSaved(true)
    } catch (error) {
      setFormError(
        error instanceof ApiError ? toBannerMessage(error) : 'Something went wrong — please try again.',
      )
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <ProfileSection
      title="Skills"
      description="Enter a skill in English or Romanized Nepali, such as &ldquo;wiring ghar&rdquo; or &ldquo;wiring at house&rdquo;."
      onSubmit={handleFormSubmit}
      isSubmitting={isSubmitting}
      isSaved={isSaved}
      error={formError}
    >
      <fieldset disabled={isSubmitting} className="flex min-w-0 flex-col gap-4">
        <NaturalLanguageSkillAssistant
          context="worker"
          onAcceptSkill={(name, _requirement, escoOnly) => {
            markSkillsEdited([...withoutSkills(skillInput, [name]), name])
            if (escoOnly) setEscoLabels((labels) => [...withoutSkills(labels, [name]), name])
          }}
          isPendingReview={(name) => includesSkill(skillInput, name) && includesSkill(escoLabels, name)}
          isSentForReview={(name) => includesSkill(sentEscoLabels, name)}
          selectedAs={(name) =>
            includesSkill([...skillInput, ...selectedSkills.map((skill) => skill.name)], name) ? 'claimed' : null
          }
        />
        <SkillChipInput
          ref={skillInputRef}
          label="Your skills"
          hint="Press Add or Enter to compare matches. Choose a skill or leave the phrase for automatic matching when you save."
          value={skillInput}
          onChange={markSkillsEdited}
          reviewOnly={escoLabels}
        />

        {matchableCount > 0 && !isSubmitting && (
          <WorkerSkillSuggestions
            terms={matchableSkills}
            onSelect={(term, skill) => selectSkill(skill, term)}
            onReject={rejectPreview}
          />
        )}

        {matchableCount > 0 && (
          <p className="text-sm font-medium text-neutral-status-text">
            {matchableCount} {matchableCount === 1 ? 'skill is' : 'skills are'} ready to save.
            Review the matches above, then click Save.
          </p>
        )}

        <div>
          <Button
            ref={skillDecisionFocusRef}
            type="button"
            variant="secondary"
            aria-expanded={showManualPicker}
            aria-controls={manualPickerId}
            onClick={() => setShowManualPicker((current) => !current)}
          >
            Choose a skill manually
          </Button>
        </div>

        {showManualPicker && (
          <ManualSkillPicker
            id={manualPickerId}
            onSelect={(skill) => selectSkill(skill)}
            onCancel={() => {
              setShowManualPicker(false)
              restoreSkillDecisionFocus()
            }}
          />
        )}

        {reviewableMatches.length > 0 && (
          <div className="flex flex-col gap-3">
            {reviewableMatches.map((match) => (
              <SkillMatchReview
                key={`${match.input_term}-${match.matched_skill?.id ?? 'unmatched'}`}
                match={match}
                onAccept={() => {
                  if (match.matched_skill) {
                    setProtectedSkillIds((current) => {
                      const next = new Set(current)
                      next.add(match.matched_skill!.id)
                      return next
                    })
                    setEditNotice(`Automatic match kept: ${match.matched_skill.name}.`)
                  }
                  dismissAcceptedMatch(match)
                  restoreSkillDecisionFocus()
                }}
                onChoose={(skill) => replaceAutomaticMatch(match, skill)}
                reviewLabel="Not the job I was looking for"
                onRequestReview={() => queueAutomaticMatchForReview(match)}
              />
            ))}
          </div>
        )}

        {queuedReviews.length > 0 && (
          <section
            role="status"
            aria-label="Skill reviews waiting to be saved"
            className="rounded-md bg-warning-bg p-3 text-warning-text"
          >
            <p className="text-sm font-semibold">Admin review queued</p>
            <ul className="mt-2 flex flex-col gap-2">
              {queuedReviews.map((queued) => (
                <li
                  key={skillPhraseKey(queued.term)}
                  className="flex flex-wrap items-center justify-between gap-2 text-sm"
                >
                  <span>
                    &ldquo;{queued.term}&rdquo; will be sent when you save
                    {queued.match?.matched_skill &&
                    !selectedSkills.some(
                      (skill) => skill.id === queued.match?.matched_skill?.id,
                    )
                      ? `, and ${queued.match.matched_skill.name} will be removed from your profile`
                      : ''}
                    .
                  </span>
                  <Button
                    type="button"
                    variant="secondary"
                    aria-label={`Cancel review for ${queued.term}`}
                    onClick={() => cancelQueuedReview(queued)}
                  >
                    Cancel review
                  </Button>
                </li>
              ))}
            </ul>
          </section>
        )}

        {editNotice && (
          <p role="status" className="text-sm font-medium text-neutral-status-text">
            {editNotice}
          </p>
        )}

        {selectedSkills.length > 0 && (
          <div>
            <p className="mb-1 text-sm font-semibold text-text-primary">Selected standardized skills</p>
            <ul className="flex flex-col gap-2" aria-label="Selected standardized skills">
              {selectedSkills.map((skill) => {
                const match = skillMatches.find((candidate) => candidate.matched_skill?.id === skill.id)
                const alternatives = match?.suggestions.filter((candidate) => candidate.id !== skill.id) ?? []
                const isExpanded = expandedSkillId === skill.id

                return (
                  <li key={skill.id} className="rounded-md bg-neutral-status-bg text-neutral-status-text">
                    <div className="flex items-stretch">
                      <button
                        type="button"
                        className="flex min-h-touch flex-1 items-center justify-between gap-3 rounded-l-md px-3 py-2 text-left hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-primary"
                        aria-expanded={isExpanded}
                        aria-controls={`skill-match-details-${skill.id}`}
                        onClick={() => setExpandedSkillId(isExpanded ? null : skill.id)}
                      >
                        <span>
                          <span className="block text-sm font-semibold">{skill.name}</span>
                          <span className="block text-xs font-normal text-text-secondary">
                            {skill.category ? `${skill.category} → ` : ''}{skill.subcategory}
                          </span>
                        </span>
                        <span className="text-xs font-semibold">
                          {match ? `${Math.round(match.confidence)}% match` : 'View details'}
                        </span>
                      </button>
                      <button
                        type="button"
                        className="flex min-h-touch min-w-touch items-center justify-center rounded-r-md border-l border-text-secondary/20 hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-primary"
                        aria-label={`Remove ${skill.name} (${skill.subcategory})`}
                        onClick={() => {
                          setSelectedSkills((current) =>
                            current.filter((candidate) => candidate.id !== skill.id),
                          )
                          setProtectedSkillIds((current) => {
                            const updated = new Set(current)
                            updated.delete(skill.id)
                            return updated
                          })
                          setSkillMatches((current) =>
                            current.filter((candidate) => candidate.matched_skill?.id !== skill.id),
                          )
                          setExpandedSkillId((current) => current === skill.id ? null : current)
                          setIsSaved(false)
                          setUnmatchedTerms([])
                          setSubmittedReviewTerms([])
                          setEditNotice(`${skill.name} removed. Save this section to apply the change.`)
                          restoreSkillDecisionFocus()
                        }}
                      >
                        <X aria-hidden="true" size={18} />
                      </button>
                    </div>

                    {isExpanded && (
                      <div
                        id={`skill-match-details-${skill.id}`}
                        role="region"
                        aria-label={`Match details for ${skill.name}`}
                        className="border-t border-text-secondary/20 px-3 py-3"
                      >
                        {match ? (
                          <>
                            <p className="text-sm">
                              &ldquo;{match.input_term}&rdquo; matched to <strong>{skill.name}</strong> with a{' '}
                              <strong>{Math.round(match.confidence)}% score</strong>.
                            </p>
                            {alternatives.length > 0 ? (
                              <div className="mt-3">
                                <p className="text-sm font-semibold">Other match options</p>
                                <div className="mt-2 flex flex-wrap gap-2">
                                  {alternatives.map((alternative) => (
                                    <Button
                                      key={alternative.id}
                                      type="button"
                                      variant="secondary"
                                      onClick={() => replaceAutomaticMatch(match, alternative)}
                                    >
                                      {alternative.name} ({Math.round(alternative.confidence)}%)
                                    </Button>
                                  ))}
                                </div>
                              </div>
                            ) : (
                              <p className="mt-2 text-sm text-text-secondary">No other close matches were found.</p>
                            )}
                          </>
                        ) : (
                          <p className="text-sm text-text-secondary">
                            This saved skill has no match score from the current session. Add the phrase again and save to recalculate it.
                          </p>
                        )}
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>
          </div>
        )}

        <UnmatchedTermNotice terms={unmatchedTerms} />
        {skillMatches.filter((match) =>
          !match.matched_skill && match.suggestions.length > 0 && unmatchedTerms.includes(match.input_term),
        ).map((match) => (
          <SkillChoices
            key={skillMatchKey(match)}
            term={match.input_term}
            choices={match.suggestions}
            onSelect={(skill) => selectSkill(skill, match.input_term)}
          />
        ))}

        <SubmittedReviewNotice terms={submittedReviewTerms} />
      </fieldset>
    </ProfileSection>
  )
}

function AvailabilitySection({ profile }: { profile: WorkerProfile }) {
  const queryClient = useQueryClient()
  const [isSaved, setIsSaved] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
    setError,
  } = useForm<WorkerAvailabilityFormValues>({
    resolver: zodResolver(workerAvailabilitySchema),
    defaultValues: {
      is_available: profile.is_available,
      expected_wage: profile.expected_wage ?? '',
      preferred_travel_radius_km:
        profile.preferred_travel_radius_km !== null ? String(profile.preferred_travel_radius_km) : '',
    },
  })

  const onSubmit = async (values: WorkerAvailabilityFormValues) => {
    setFormError(null)
    setIsSaved(false)

    try {
      const updated = await updateWorkerProfile({
        is_available: values.is_available,
        expected_wage: values.expected_wage === '' ? null : Number(values.expected_wage),
        preferred_travel_radius_km:
          values.preferred_travel_radius_km === '' ? null : Number(values.preferred_travel_radius_km),
      })
      queryClient.setQueryData(WORKER_PROFILE_QUERY_KEY, updated)
      setIsSaved(true)
    } catch (error) {
      if (error instanceof ApiError) {
        const fieldErrors = toFieldErrors(error)
        if (fieldErrors) {
          for (const [field, message] of Object.entries(fieldErrors)) {
            setError(field as keyof WorkerAvailabilityFormValues, { type: 'server', message })
          }
        } else {
          setFormError(toBannerMessage(error))
        }
      } else {
        setFormError('Something went wrong — please try again.')
      }
    }
  }

  return (
    <ProfileSection
      title="Availability & Wage"
      onSubmit={handleSubmit(onSubmit)}
      isSubmitting={isSubmitting}
      isSaved={isSaved}
      error={formError}
    >
      <div className="flex items-center gap-2">
        <input
          type="checkbox"
          id="is-available"
          {...register('is_available')}
          className="h-5 w-5 min-h-touch min-w-touch"
        />
        <label htmlFor="is-available" className="text-base text-text-primary">
          Available for work
        </label>
      </div>
      <TextField
        label="Expected wage"
        hint="Optional — leave blank to remove"
        inputMode="decimal"
        error={errors.expected_wage?.message}
        {...register('expected_wage')}
      />
      <TextField
        label="Preferred travel radius (km)"
        hint="Optional — leave blank to remove"
        inputMode="numeric"
        error={errors.preferred_travel_radius_km?.message}
        {...register('preferred_travel_radius_km')}
      />
    </ProfileSection>
  )
}
