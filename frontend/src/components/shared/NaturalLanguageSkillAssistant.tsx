import { useId, useRef, useState } from 'react'
import { analyzeOccupationalText, fetchReadiness } from '@/api/endpoints/taxonomy'
import { ApiError, toBannerMessage, toFieldErrors } from '@/api/errors'
import type { OccupationalRequirement, OccupationalTextAnalysisResult } from '@/types/taxonomy'
import { Button } from '@/components/primitives/Button'

/** Only an explicit label may decide which list a job skill joins. */
function isExplicitJobRequirement(requirement?: OccupationalRequirement) {
  return requirement === 'required' || requirement === 'preferred'
}

/** How a review-only skill compares with what the person described. */
const RELATION_LABELS: Record<string, string> = {
  broader: 'more general than what you described',
  narrower: 'more specific than what you described',
  related: 'related, but not the same skill',
}

/** Why a suggestion or a claim was held back. */
const REASON_LABELS: Record<string, string> = {
  contradictory_provider_claims: 'read as both a yes and a no in your description',
  possible_contradiction: 'may conflict with something your description rules out',
  contradiction_not_checked: 'could not be checked against what your description rules out',
  normalized_concept_more_specific_than_source: 'was read as something more specific than you wrote',
  learning_is_not_possessed_skill: 'described as something to learn',
  uncertain_clause: 'your description sounds unsure about this',
  authorization_is_not_skill: 'a licence or authorization, not a skill',
}

const NEGATION_LABELS: Record<string, string> = {
  ability: 'described as something you do not do',
  not_mandatory: 'described as not mandatory',
  excluded: 'described as not wanted',
}

const OCCUPATION_RELATIONS: Record<string, string> = {
  broader: 'more general than what you described',
  narrower: 'more specific than what you described',
  related: 'related, but not the same occupation',
}

const UNKNOWN_REASON = 'needs a manual check'

const PROVIDER_ERRORS: Record<string, string> = {
  feature_disabled: 'AI suggestions are turned off.',
  not_configured: 'AI suggestions are not set up.',
  quota_exhausted: 'The AI service has reached its usage limit. Try again later.',
  quota_deferred: 'The AI service has reached its usage limit. Try again later.',
  timeout: 'The AI service took too long to answer.',
  invalid_response: 'The AI service sent an answer we could not use.',
  provider_unavailable: 'The AI service is temporarily unavailable.',
}

/** Look up wording for a backend value, ignoring inherited keys such as `constructor`. */
const wording = (labels: Record<string, string>, value: string, fallback: string) =>
  Object.hasOwn(labels, value) ? labels[value] : fallback

/** A held-back suggestion's relation is a placeholder, so its reason comes first. */
const whyReviewOnly = (item: { relation?: string; review_reason?: string }) =>
  item.review_reason
    ? wording(REASON_LABELS, item.review_reason, UNKNOWN_REASON)
    : wording(RELATION_LABELS, item.relation ?? '', 'not confirmed as the same skill')

const samePhrase = (first: string, second: string) =>
  first.trim().toLocaleLowerCase() === second.trim().toLocaleLowerCase()

const HEADING = 'text-sm font-semibold text-text-primary'
const NOTE = 'mt-1 text-sm text-text-secondary'
const PLAIN_ITEM = 'break-words rounded-sm border border-text-secondary/20 p-2 text-sm text-text-primary'

interface Props {
  context: 'worker' | 'job'
  /** `escoOnly` names have no local skill: send them for review, never match them automatically. */
  onAcceptSkill: (name: string, requirement: OccupationalRequirement, escoOnly: boolean) => void
  /** Where the form already has this skill, if anywhere. The form is the only record of what was added. */
  selectedAs?: (name: string) => OccupationalRequirement | null
  /** Whether the form holds this ESCO name for review on save, not a local skill of the same name. */
  isPendingReview?: (name: string) => boolean
  /** Whether a successful save already sent this ESCO name for review. */
  isSentForReview?: (name: string) => boolean
}

export function NaturalLanguageSkillAssistant({
  context, onAcceptSkill, selectedAs = () => null, isPendingReview = () => false, isSentForReview = () => false,
}: Props) {
  const id = useId()
  const [text, setText] = useState('')
  const [result, setResult] = useState<OccupationalTextAnalysisResult | null>(null)
  const [isProcessing, setIsProcessing] = useState(false)
  const [isPreparing, setIsPreparing] = useState(false)
  const analysisNumber = useRef(0)
  const [error, setError] = useState<string | null>(null)
  const [privacyConfirmed, setPrivacyConfirmed] = useState(false)

  const submit = async () => {
    if (!text.trim() || !privacyConfirmed) return
    setIsProcessing(true)
    setError(null)
    setResult(null)
    setIsPreparing(false)
    // Asked once per analysis, only to explain a slow one. It never delays the analysis.
    const current = ++analysisNumber.current
    fetchReadiness().then(({ semantic }) => {
      // A late answer to an earlier analysis says nothing about this one.
      if (current === analysisNumber.current) setIsPreparing(semantic === 'loading')
    }).catch(() => {})
    try {
      setResult(await analyzeOccupationalText(text.trim(), context))
    } catch (requestError) {
      const message =
        requestError instanceof ApiError
          ? toFieldErrors(requestError)?.text ?? toBannerMessage(requestError)
          : 'The description could not be processed.'
      setError(`${message} You can still add skills manually below.`)
    } finally {
      setIsProcessing(false)
    }
  }

  const claims = result?.contextual_skills ?? []
  const claimsFor = (phrase: string) => claims.filter((claim) => samePhrase(claim.phrase, phrase))

  const localSuggestions = (result?.local_skill_suggestions ?? []).map((item) => ({
    key: `local-${item.id}`,
    name: item.name,
    phrase: item.input_phrase,
    requirement: item.requirement ?? (context === 'job' ? 'unspecified' : 'claimed') as OccupationalRequirement,
    escoOnly: false,
  }))
  const escoSuggestions = (result?.esco_skill_suggestions ?? []).filter((item) => item.confirmation_eligible).map((item) => ({
    key: `esco-${item.concept_uri}`,
    name: item.preferred_label,
    phrase: item.input_phrase,
    requirement: item.requirement,
    escoOnly: true,
  }))
  type Suggestion = (typeof localSuggestions)[number]

  const confirmableIds = new Set((result?.local_skill_suggestions ?? []).map((item) => item.id))
  const reviewOnly = [
    ...(result?.local_skill_review_suggestions ?? []).filter((item) => !confirmableIds.has(item.id)).map((item) => ({
      key: `local-${item.id}-${item.input_phrase}`, name: item.name, phrase: item.input_phrase, why: whyReviewOnly(item), escoOnly: false,
    })),
    ...(result?.esco_skill_suggestions ?? []).filter((item) => !item.confirmation_eligible).map((item) => ({
      key: `esco-${item.concept_uri}-${item.input_phrase}`, name: item.preferred_label, phrase: item.input_phrase, why: whyReviewOnly(item), escoOnly: true,
    })),
  ]

  const negated = (result?.negated_skills ?? []).filter(
    (item, index, all) => all.findIndex((other) => samePhrase(other.phrase, item.phrase)) === index,
  ).map((item) => {
    const own = claimsFor(item.phrase)
    const contradicted = own.some((claim) => claim.reason === 'contradictory_provider_claims')
    const type = own.find((claim) => claim.negation_type)?.negation_type
    return {
      ...item,
      why: contradicted ? REASON_LABELS.contradictory_provider_claims : type ? wording(NEGATION_LABELS, type, '') : '',
    }
  })
  // The backend may list a negated phrase as unresolved too; saying why once is enough.
  const unresolved = (result?.unresolved_terms ?? [])
    .filter((phrase) => !negated.some((item) => samePhrase(item.phrase, phrase)))
    .map((phrase) => {
      const claim = claimsFor(phrase).find((item) => item.reason) ?? claimsFor(phrase)[0]
      return {
        phrase,
        normalized_english: claim?.normalized_english ?? phrase,
        why: claim?.reason ? wording(REASON_LABELS, claim.reason, UNKNOWN_REASON) : '',
      }
    })

  /** Stated details that the skill name may leave out, exactly as the backend reports them. */
  const renderDetails = (phrase: string) => {
    const details = [...new Set(claimsFor(phrase).flatMap((claim) => claim.unresolved_qualifiers ?? []))]
    return details.length > 0 && (
      <span className="block text-text-secondary">
        Check this detail, which the skill may not cover: {details.map((detail) => `“${detail}”`).join(', ')}
      </span>
    )
  }

  const renderClaims = (items: typeof unresolved, labelledBy: string) => (
    <ul aria-labelledby={labelledBy} className="mt-2 flex flex-col gap-2">
      {items.map((item) => (
        <li key={item.phrase} className={PLAIN_ITEM}>
          “{item.phrase}”
          {!samePhrase(item.phrase, item.normalized_english) && ` (read as “${item.normalized_english}”)`}
          {item.why && ` · ${item.why}`}
          {renderDetails(item.phrase)}
        </li>
      ))}
    </ul>
  )

  const requirementLabel = (requirement: OccupationalRequirement) => {
    if (context === 'job') return isExplicitJobRequirement(requirement) ? requirement : 'requirement not specified'
    return requirement === 'preferred' ? 'described as a preference' : 'from your description'
  }

  const renderSuggestions = (items: Suggestion[], labelledBy: string) => (
    <ul aria-labelledby={labelledBy} className="mt-2 flex flex-col gap-2">
      {items.map((suggestion) => {
        const selected = selectedAs(suggestion.name)
        const isAdded = selected !== null
        const isPending = suggestion.escoOnly && isPendingReview(suggestion.name)
        const isSent = suggestion.escoOnly && !isPending && isSentForReview(suggestion.name)
        const accept = (requirement: OccupationalRequirement) =>
          onAcceptSkill(suggestion.name, requirement, suggestion.escoOnly)
        const otherList = selected === 'required' ? 'preferred' : 'required'
        const needsChoice = context === 'job' && !isExplicitJobRequirement(suggestion.requirement)
        return (
          <li key={suggestion.key} className="flex flex-wrap items-center justify-between gap-2 rounded-sm bg-surface-muted p-2 text-sm">
            <div className="min-w-0 break-words">
              <p className="text-text-primary">{suggestion.name} · {requirementLabel(suggestion.requirement)}</p>
              {suggestion.phrase && <p className="text-text-secondary">You wrote “{suggestion.phrase}”</p>}
              {renderDetails(suggestion.phrase)}
              {context === 'job' && isAdded && <p className="font-medium text-text-primary">In your {selected} skills</p>}
              {isPending && <p className="font-medium text-warning-text">Not submitted yet. Save to send it for review.</p>}
            </div>
            {isSent ? (
              <p className="font-medium text-success-text">Sent for review</p>
            ) : needsChoice && !isAdded ? (
              <div className="flex flex-wrap gap-2">
                <Button type="button" onClick={() => accept('required')}>Add as required</Button>
                <Button type="button" onClick={() => accept('preferred')}>Add as preferred</Button>
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  disabled={isAdded}
                  onClick={() => accept(suggestion.requirement)}
                >{isAdded ? 'Added' : 'Add'}</Button>
                {context === 'job' && isAdded && (
                  <Button type="button" variant="secondary" onClick={() => accept(otherList)}>Move to {otherList}</Button>
                )}
              </div>
            )}
          </li>
        )
      })}
    </ul>
  )

  const hasSuggestions = localSuggestions.length + escoSuggestions.length > 0
  const uncheckedConflicts = !['not_needed', 'complete', undefined, null].includes(result?.contradiction_check)

  return (
    <section className="rounded-md border border-text-secondary/20 bg-surface p-4" aria-label="Natural-language skill assistant">
      <div className="flex flex-col gap-3">
        <div>
          <label htmlFor={`occupational-text-${context}`} className="text-base font-semibold text-text-primary">
            Describe {context === 'job' ? 'the work needed' : 'your work experience'}
          </label>
          <p className="mt-1 text-sm text-text-secondary">
            English, नेपाली, Romanized Nepali, or mixed language. Remove names and contact details.
          </p>
        </div>
        <textarea
          id={`occupational-text-${context}`}
          rows={3}
          value={text}
          maxLength={5000}
          onChange={(event) => {
            setText(event.target.value)
            setPrivacyConfirmed(false)
          }}
          className="rounded-sm border border-text-secondary/30 bg-surface px-3 py-2 text-base text-text-primary focus:border-brand-primary"
        />
        {text.trim() && (
          <div className="rounded-sm bg-surface-muted p-3 text-sm text-text-secondary">
            <p className="font-medium text-text-primary">Preview of the text to be processed</p>
            <p className="mt-1 whitespace-pre-wrap">{text.trim()}</p>
            <p className="mt-2">
              When AI suggestions are enabled, this text is sent to an external AI provider (Google Gemini or Groq). Otherwise it is only checked against known local skills.
            </p>
            <label className="mt-2 flex items-start gap-2">
              <input
                type="checkbox"
                checked={privacyConfirmed}
                onChange={(event) => setPrivacyConfirmed(event.target.checked)}
              />
              <span>I removed names, contact details, exact addresses, employer identities, and confidential information.</span>
            </label>
            <p className="mt-1 text-xs">Automated checks cannot guarantee removal of all personal information.</p>
          </div>
        )}
        <div><Button type="button" onClick={submit} disabled={isProcessing || !text.trim() || !privacyConfirmed}>{isProcessing ? 'Processing…' : 'Suggest skills'}</Button></div>
      </div>

      {error && <p role="alert" className="mt-3 text-sm font-medium text-danger-text">{error}</p>}
      <div aria-live="polite">
        {isProcessing && (
          <p className="mt-3 text-sm text-text-secondary">
            Checking your description…{' '}
            {isPreparing && 'Similar-skill search is still starting, so this may take longer than usual. '}
            You can keep adding skills manually below.
          </p>
        )}
        {result && (
          <div className="mt-4 flex flex-col gap-4">
            {result.provider_error && (
              <p className="text-sm text-text-secondary">
                {wording(PROVIDER_ERRORS, result.provider_error, 'AI suggestions are not available right now.')} Your text was still checked for skills we already know. You can also add skills manually below.
              </p>
            )}
            {!result.provider_error && result.semantic_retrieval === 'unavailable' && (
              <p className="text-sm text-text-secondary">
                Some similar-skill suggestions are unavailable right now. {isPreparing && 'The search was still starting, so trying again shortly may help. '}You can still add skills manually below.
              </p>
            )}
            {uncheckedConflicts && (
              <p className="text-sm text-text-secondary">We could not confirm that every suggestion was checked against what your description rules out.</p>
            )}
            {localSuggestions.length > 0 && (
              <div>
                <h4 id={`${id}-local`} className={HEADING}>Skills you can add</h4>
                {renderSuggestions(localSuggestions, `${id}-local`)}
              </div>
            )}
            {escoSuggestions.length > 0 && (
              <div>
                <h4 id={`${id}-esco`} className={HEADING}>Not in our skill list yet</h4>
                <p className={NOTE}>These names come from ESCO, the European skills list. If you add one, it is sent to our team for review when you save this form. It is not saved as a matching skill.</p>
                {renderSuggestions(escoSuggestions, `${id}-esco`)}
              </div>
            )}
            {reviewOnly.length > 0 && (
              <div>
                <h4 id={`${id}-review`} className={HEADING}>Similar skills, for review only</h4>
                <p className={NOTE}>We could not confirm these, so they cannot be added from here. If one is right, add it manually below.</p>
                <ul aria-labelledby={`${id}-review`} className="mt-2 flex flex-col gap-2">
                  {reviewOnly.map((item) => (
                    <li key={item.key} className={PLAIN_ITEM}>
                      {item.name} · {item.why} (“{item.phrase}”)
                      {item.escoOnly && ' · from ESCO, not our skill list'}
                      {renderDetails(item.phrase)}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {unresolved.length > 0 && (
              <div>
                <h4 id={`${id}-unresolved`} className={HEADING}>Could not be confirmed</h4>
                <p className={NOTE}>We could not confirm a skill for these. If they matter, add the skill manually below.</p>
                {renderClaims(unresolved, `${id}-unresolved`)}
              </div>
            )}
            {negated.length > 0 && (
              <div>
                <h4 id={`${id}-negated`} className={HEADING}>Read as a “no”, so not suggested</h4>
                <p className={NOTE}>If we misread one, add the skill manually below.</p>
                {renderClaims(negated, `${id}-negated`)}
              </div>
            )}
            {(result.occupation_suggestions ?? []).length > 0 && (
              <p className="text-sm text-text-secondary">
                Occupational suggestions (not verified identities):{' '}
                {result.occupation_suggestions.map((item) => {
                  const relation = item.concept?.relation
                  const label = item.concept?.preferred_label ?? item.normalized_english
                  return relation && relation !== 'equivalent'
                    ? `${label} (${wording(OCCUPATION_RELATIONS, relation, 'not confirmed as the same occupation')})`
                    : label
                }).join(', ')}
              </p>
            )}
            {result.validated_qualifications && result.validated_qualifications.length > 0 && (
              <p className="text-sm text-text-secondary">Qualifications or authorizations were detected for review; they are not verified credentials or skill assignments.</p>
            )}
            {!hasSuggestions && reviewOnly.length === 0 && unresolved.length === 0 && (
              <p className="text-sm text-text-secondary">No skills were suggested. Add them manually below.</p>
            )}
          </div>
        )}
      </div>
    </section>
  )
}
