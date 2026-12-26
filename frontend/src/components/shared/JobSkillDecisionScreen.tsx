import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { updateJob } from '@/api/endpoints/jobs'
import { ApiError, toBannerMessage } from '@/api/errors'
import { MY_JOBS_QUERY_KEY } from '@/hooks/useMyJobs'
import { ownerJobQueryKey } from '@/hooks/useOwnerJob'
import type { EmployerJobPost } from '@/types/job'
import type { SkillMatch } from '@/types/profile'
import type { SkillTagSummary } from '@/types/skill'
import { Button } from '@/components/primitives/Button'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { SkillMatchReview } from './SkillMatchReview'
import { withoutSkills } from '@/lib/skillNames'
import { SubmittedReviewNotice, UnmatchedTermNotice } from './UnmatchedTermNotice'
import type { LocalizedText } from '@/i18n/messages'

type SkillKind = 'required' | 'preferred'

interface JobSkillDecisionScreenProps {
  job: EmployerJobPost
  wasCreated: boolean
  /** Phrases the employer chose to send for review; the save that led here recorded them. */
  submittedReviewTerms?: string[]
}

const reviewable = (matches: SkillMatch[]) =>
  matches.filter((match) => match.matched_skill !== null && match.method !== 'exact_name')

export function JobSkillDecisionScreen({ job: initialJob, wasCreated, submittedReviewTerms = [] }: JobSkillDecisionScreenProps) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [job, setJob] = useState(initialJob)
  const [requiredNames, setRequiredNames] = useState(() => job.required_skills.map((skill) => skill.name))
  const [preferredNames, setPreferredNames] = useState(() => job.preferred_skills.map((skill) => skill.name))
  const [requiredMatches, setRequiredMatches] = useState(() => reviewable(job.required_skill_matches))
  const [preferredMatches, setPreferredMatches] = useState(() => reviewable(job.preferred_skill_matches))
  // Matches the employer replaced or sent for review; the others still support their skill.
  const [discarded, setDiscarded] = useState<SkillMatch[]>([])
  // Ids of replacements the employer chose; no automatic match is needed to keep these.
  const [chosenIds, setChosenIds] = useState<Record<SkillKind, number[]>>({ required: [], preferred: [] })
  const [requiredReviews, setRequiredReviews] = useState<string[]>([])
  const [preferredReviews, setPreferredReviews] = useState<string[]>([])
  const [isSaving, setIsSaving] = useState(false)
  const [isFinished, setIsFinished] = useState(false)
  const [error, setError] = useState<LocalizedText | null>(null)

  const updateNames = (kind: SkillKind, updater: (names: string[]) => string[]) => {
    if (kind === 'required') setRequiredNames(updater)
    else setPreferredNames(updater)
  }
  const updateMatches = (kind: SkillKind, updater: (matches: SkillMatch[]) => SkillMatch[]) => {
    if (kind === 'required') setRequiredMatches(updater)
    else setPreferredMatches(updater)
  }

  /** Whether an explicit choice or another phrase, such as an exact name, also stands for this match's skill. */
  const isKeptWithout = (kind: SkillKind, match: SkillMatch) =>
    chosenIds[kind].some((id) => id === match.matched_skill?.id) ||
    (kind === 'required' ? job.required_skill_matches : job.preferred_skill_matches).some(
      (candidate) =>
        candidate !== match &&
        !discarded.includes(candidate) &&
        candidate.matched_skill?.id === match.matched_skill?.id,
    )

  const accept = (kind: SkillKind, match: SkillMatch) => {
    updateMatches(kind, (matches) => matches.filter((candidate) => candidate !== match))
  }

  const choose = (kind: SkillKind, match: SkillMatch, replacement: SkillTagSummary) => {
    const matchedName = isKeptWithout(kind, match) ? undefined : match.matched_skill?.name
    const otherKind = kind === 'required' ? 'preferred' : 'required'
    updateNames(kind, (names) => {
      const withoutMatch = matchedName ? names.filter((name) => name !== matchedName) : names
      return withoutMatch.includes(replacement.name) ? withoutMatch : [...withoutMatch, replacement.name]
    })
    // A skill is either required or preferred; the latest choice wins.
    setChosenIds((current) => ({
      ...current,
      [kind]: [...current[kind], replacement.id],
      [otherKind]: current[otherKind].filter((id) => id !== replacement.id),
    }))
    updateNames(otherKind, (names) => names.filter((name) => name !== replacement.name))
    updateMatches(otherKind, (matches) =>
      matches.filter((candidate) => candidate.matched_skill?.id !== replacement.id))
    updateMatches(kind, (matches) => matches.filter((candidate) => candidate !== match))
    setDiscarded((current) => [...current, match])
  }

  const requestReview = (kind: SkillKind, match: SkillMatch) => {
    const matchedSkill = match.matched_skill
    if (matchedSkill && !isKeptWithout(kind, match)) {
      updateNames(kind, (names) => names.filter((name) => name !== matchedSkill.name))
    }
    setDiscarded((current) => [...current, match])
    updateMatches(kind, (current) => current.filter((candidate) => candidate !== match))
    if (kind === 'required') {
      setRequiredReviews((terms) => terms.includes(match.input_term) ? terms : [...terms, match.input_term])
    } else {
      setPreferredReviews((terms) => terms.includes(match.input_term) ? terms : [...terms, match.input_term])
    }
  }

  const saveDecisions = async () => {
    setError(null)
    setIsSaving(true)
    try {
      const updated = await updateJob(job.id, {
        required_skills_input: requiredNames,
        preferred_skills_input: preferredNames,
        required_skills_review_input: requiredReviews,
        preferred_skills_review_input: preferredReviews,
      })
      setJob(updated)
      queryClient.setQueryData(ownerJobQueryKey(updated.id), updated)
      await queryClient.invalidateQueries({ queryKey: MY_JOBS_QUERY_KEY })
      setIsFinished(true)
    } catch (saveError) {
      setError({
        text: (t) =>
          saveError instanceof ApiError ? toBannerMessage(saveError, t) : t('jobForm.decisions.failed'),
      })
    } finally {
      setIsSaving(false)
    }
  }

  const cards: Array<{ kind: SkillKind; match: SkillMatch }> = [
    ...requiredMatches.map((match) => ({ kind: 'required' as const, match })),
    ...preferredMatches.map((match) => ({ kind: 'preferred' as const, match })),
  ]

  return (
    <div className="flex flex-col gap-4">
      <div role="status" className="rounded-md bg-success-bg p-4 text-success-text">
        <p className="font-semibold">{wasCreated ? t('jobForm.decisions.published') : t('jobForm.decisions.updated')}</p>
        {!isFinished && cards.length > 0 && <p className="mt-1 text-sm">{t('jobForm.decisions.check')}</p>}
        {isFinished && <p className="mt-1 text-sm">{t('jobForm.decisions.saved')}</p>}
      </div>
      {error && <ErrorBanner message={error.text(t)} />}
      {!isFinished && cards.map(({ kind, match }) => (
        <div key={`${kind}-${match.input_term}-${match.matched_skill?.id ?? 'unmatched'}`} className="flex flex-col gap-2">
          <p className="text-sm font-semibold text-text-primary">{kind === 'required' ? t('jobForm.decisions.requiredSkill') : t('jobForm.decisions.preferredSkill')}</p>
          <SkillMatchReview
            match={match}
            onAccept={() => accept(kind, match)}
            onChoose={(skill) => choose(kind, match, skill)}
            onRequestReview={() => requestReview(kind, match)}
          />
        </div>
      ))}
      <UnmatchedTermNotice terms={withoutSkills([...job.unmatched_required_terms, ...job.unmatched_preferred_terms], submittedReviewTerms)} />
      <SubmittedReviewNotice terms={submittedReviewTerms} />
      {!isFinished && (cards.length > 0 || discarded.length > 0) && (
        <Button type="button" onClick={saveDecisions} isLoading={isSaving} className="self-start">
          {t('jobForm.decisions.save')}
        </Button>
      )}
      <Button type="button" variant={isFinished || cards.length === 0 ? 'primary' : 'secondary'} onClick={() => navigate(`/employer/jobs/${job.id}`)} className="self-start">
        {t('jobForm.decisions.viewJob')}
      </Button>
    </div>
  )
}
