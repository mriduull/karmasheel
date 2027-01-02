import { useEffect, useId, useRef, useState } from 'react'
import type { UseFormRegisterReturn } from 'react-hook-form'
import { useTranslation } from 'react-i18next'
import { analyzeOccupationalText, fetchReadiness } from '@/api/endpoints/taxonomy'
import { ApiError, fieldMessage, toBannerMessage } from '@/api/errors'
import { en } from '@/i18n/locales/en'
import type { OccupationalRequirement, OccupationalTextAnalysisResult } from '@/types/taxonomy'
import { Button } from '@/components/primitives/Button'
import type { LocalizedText } from '@/i18n/messages'
import { textLanguage } from '@/i18n/language'
import { taxonomyName } from '@/i18n/taxonomy'
import { StoredText } from '@/components/primitives/StoredText'
import { skillPhraseSchema } from '@/validation/workerProfile'

/** Only an explicit label may decide which list a job skill joins. */
function isExplicitJobRequirement(
  requirement?: OccupationalRequirement | null,
): requirement is 'required' | 'preferred' {
  return requirement === 'required' || requirement === 'preferred'
}

/** Look up the text key for a backend value, ignoring inherited keys such as
 * `constructor`. A value without its own wording gets `other`. */
const known = <Group extends object>(group: Group, value: string) =>
  (Object.hasOwn(group, value) ? value : 'other') as keyof Group

const relationKey = (value: string) =>
  `assistant.relation.${known(en.assistant.relation, value)}` as const
const reasonKey = (value: string) =>
  `assistant.reason.${known(en.assistant.reason, value)}` as const
const occupationRelationKey = (value: string) =>
  `assistant.occupationRelation.${known(en.assistant.occupationRelation, value)}` as const
const providerErrorKey = (value: string) =>
  `assistant.providerError.${known(en.assistant.providerError, value)}` as const

const isNegation = (value: string): value is keyof typeof en.assistant.negation =>
  Object.hasOwn(en.assistant.negation, value)

/** A held-back suggestion's relation is a placeholder, so its reason comes first. */
const whyReviewOnly = (item: { relation?: string; review_reason?: string }) =>
  item.review_reason ? reasonKey(item.review_reason) : relationKey(item.relation ?? '')

const samePhrase = (first: string, second: string) =>
  first.trim().toLocaleLowerCase() === second.trim().toLocaleLowerCase()

const HEADING = 'text-sm font-semibold text-text-primary'
const NOTE = 'mt-1 text-sm text-text-secondary'
const PLAIN_ITEM = 'break-words rounded-sm border border-text-secondary/20 p-2 text-sm text-text-primary'

interface Props {
  context: 'worker' | 'job'
  /** The employer form owns the published description, including edits and copied jobs. */
  descriptionField?: UseFormRegisterReturn<'description'> & { value: string }
  descriptionError?: string
  /** Review-only terms go to the admin queue on save and never enter skill matching. */
  onAcceptSkill: (name: string, requirement: OccupationalRequirement, reviewOnly: boolean) => void
  /** Called with an added local skill, so that the form can show its display name. */
  onAcceptLocalSkill?: (skill: { id: number; name: string; name_ne?: string }) => void
  /** Where the form already has this skill, if anywhere. The form is the only record of what was added. */
  selectedAs?: (name: string) => OccupationalRequirement | null
  /** Whether this term is queued for review, independently of a same-named local skill. */
  isPendingReview?: (name: string) => boolean
  /** Whether a successful save already sent this term for review. */
  isSentForReview?: (name: string) => boolean
}

export function NaturalLanguageSkillAssistant({
  context, descriptionField, descriptionError, onAcceptSkill, onAcceptLocalSkill, selectedAs = () => null, isPendingReview = () => false, isSentForReview = () => false,
}: Props) {
  const { t } = useTranslation()
  const id = useId()
  const [draft, setDraft] = useState('')
  const text = descriptionField?.value ?? draft
  const [result, setResult] = useState<OccupationalTextAnalysisResult | null>(null)
  const [isProcessing, setIsProcessing] = useState(false)
  const [isPreparing, setIsPreparing] = useState(false)
  const analysisNumber = useRef(0)
  const [error, setError] = useState<LocalizedText | null>(null)
  const [privacyConfirmed, setPrivacyConfirmed] = useState(false)

  // Copying a previous job also changes the text that would be sent for analysis.
  useEffect(() => setPrivacyConfirmed(false), [text])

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
      setError({
        text: (t) => {
          const message =
            requestError instanceof ApiError
              ? fieldMessage(requestError, 'text', t) ?? toBannerMessage(requestError, t)
              : t('assistant.failed')
          return `${message} ${t('assistant.canStillAdd')}`
        },
      })
    } finally {
      setIsProcessing(false)
    }
  }

  const claims = result?.contextual_skills ?? []
  const claimsFor = (phrase: string) => claims.filter((claim) => samePhrase(claim.phrase, phrase))

  const localSuggestions = (result?.local_skill_suggestions ?? []).map((item) => ({
    key: `local-${item.id}`,
    name: item.name,
    label: taxonomyName(t, item),
    localSkill: item as { id: number; name: string; name_ne?: string } | null,
    phrase: item.input_phrase,
    requirement: item.requirement ?? (context === 'job' ? 'unspecified' : 'claimed') as OccupationalRequirement,
    escoOnly: false,
  }))
  const escoSuggestions = (result?.esco_skill_suggestions ?? []).filter((item) => item.confirmation_eligible).map((item) => ({
    key: `esco-${item.concept_uri}`,
    name: item.preferred_label,
    label: item.preferred_label,
    localSkill: null,
    phrase: item.input_phrase,
    requirement: item.requirement,
    escoOnly: true,
  }))
  type Suggestion = (typeof localSuggestions)[number]

  const confirmableIds = new Set((result?.local_skill_suggestions ?? []).map((item) => item.id))
  const reviewOnly = [
    ...(result?.local_skill_review_suggestions ?? []).filter((item) => !confirmableIds.has(item.id)).map((item) => ({
      key: `local-${item.id}-${item.input_phrase}`, label: taxonomyName(t, item), phrase: item.input_phrase, why: t(whyReviewOnly(item)), escoOnly: false,
    })),
    ...(result?.esco_skill_suggestions ?? []).filter((item) => !item.confirmation_eligible).map((item) => ({
      key: `esco-${item.concept_uri}-${item.input_phrase}`, label: item.preferred_label, phrase: item.input_phrase, why: t(whyReviewOnly(item)), escoOnly: true,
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
      canRequestReview: false,
      why: contradicted
        ? t('assistant.reason.contradictory_provider_claims')
        : type && isNegation(type)
          ? t(`assistant.negation.${type}`)
          : '',
    }
  })
  const withheld = [
    ...(result?.local_skill_review_suggestions ?? []),
    ...(result?.esco_skill_suggestions ?? []),
  ].filter((item) => item.review_reason)
  const unresolved = (result?.unresolved_terms ?? [])
    // The backend may list a negated phrase as unresolved too; saying why once is enough.
    .filter((phrase) => !negated.some((item) => samePhrase(item.phrase, phrase)))
    .map((phrase) => {
      const own = claimsFor(phrase)
      const claim = own.find((item) => item.reason) ?? own[0]
      return {
        phrase,
        // Some unresolved phrases were explicitly withheld (e.g. a learning goal).
        canRequestReview: own.every((item) => item.assignment_eligible && !item.reason)
          && !withheld.some((item) => samePhrase(item.input_phrase, phrase))
          && skillPhraseSchema.safeParse(phrase).success,
        normalized_english: claim?.normalized_english ?? phrase,
        why: claim?.reason ? t(reasonKey(claim.reason)) : '',
      }
    })

  /** Stated details that the skill name may leave out, exactly as the backend reports them. */
  const renderDetails = (phrase: string) => {
    const details = [...new Set(claimsFor(phrase).flatMap((claim) => claim.unresolved_qualifiers ?? []))]
    return details.length > 0 && (
      <span className="block text-text-secondary">
        {t('assistant.checkDetail', { details: details.map((detail) => `“${detail}”`).join(', ') })}
      </span>
    )
  }

  const renderReviewAction = (phrase: string, phraseId: string) => {
    if (isPendingReview(phrase)) return <span className="font-medium text-warning-text">{t('assistant.notSubmitted')}</span>
    if (isSentForReview(phrase)) return <span className="font-medium text-success-text">{t('assistant.sent')}</span>
    if (selectedAs(phrase) !== null) return <span className="font-medium">{t('assistant.added')}</span>

    // Send the user's words, never the assistant's interpretation or a similar skill.
    const reviewButton = (requirement: 'claimed' | 'required' | 'preferred', label: string) => (
      <Button
        type="button"
        aria-describedby={phraseId}
        onClick={() => onAcceptSkill(phrase.trim(), requirement, true)}
      >
        {label}
      </Button>
    )
    if (context === 'worker') return reviewButton('claimed', t('assistant.unresolved.request'))
    return (
      <div className="flex flex-wrap gap-2">
        {reviewButton('required', t('assistant.unresolved.required'))}
        {reviewButton('preferred', t('assistant.unresolved.preferred'))}
      </div>
    )
  }

  const renderClaims = (items: typeof unresolved, labelledBy: string) => (
    <ul aria-labelledby={labelledBy} className="mt-2 flex flex-col gap-2">
      {items.map((item, index) => (
        <li key={item.phrase} className={`${PLAIN_ITEM} flex flex-wrap items-center justify-between gap-2`}>
          <div id={`${labelledBy}-${index}`} className="min-w-0">
            “{item.phrase}”
            {!samePhrase(item.phrase, item.normalized_english) &&
              ` ${t('assistant.readAs', { text: item.normalized_english })}`}
            {item.why && ` · ${item.why}`}
            {renderDetails(item.phrase)}
          </div>
          {item.canRequestReview && renderReviewAction(item.phrase, `${labelledBy}-${index}`)}
        </li>
      ))}
    </ul>
  )

  const requirementLabel = (requirement: OccupationalRequirement) => {
    if (context === 'job') {
      return t(`assistant.requirement.${isExplicitJobRequirement(requirement) ? requirement : 'unspecified'}`)
    }
    return t(`assistant.requirement.${requirement === 'preferred' ? 'preference' : 'claimed'}`)
  }

  const renderSuggestions = (items: Suggestion[], labelledBy: string) => (
    <ul aria-labelledby={labelledBy} className="mt-2 flex flex-col gap-2">
      {items.map((suggestion) => {
        const selected = selectedAs(suggestion.name)
        const isPending = suggestion.escoOnly && isPendingReview(suggestion.name)
        const isAdded = selected !== null || isPending
        const isSent = suggestion.escoOnly && !isPending && isSentForReview(suggestion.name)
        const accept = (requirement: OccupationalRequirement) => {
          if (suggestion.localSkill) onAcceptLocalSkill?.(suggestion.localSkill)
          onAcceptSkill(suggestion.name, requirement, suggestion.escoOnly)
        }
        const otherList = selected === 'required' ? 'preferred' : 'required'
        const needsChoice = context === 'job' && !isExplicitJobRequirement(suggestion.requirement)
        return (
          <li key={suggestion.key} className="flex flex-wrap items-center justify-between gap-2 rounded-sm bg-surface-muted p-2 text-sm">
            <div className="min-w-0 break-words">
              <p className="text-text-primary"><StoredText>{suggestion.label}</StoredText> · {requirementLabel(suggestion.requirement)}</p>
              {suggestion.phrase && <p className="text-text-secondary">{t('assistant.youWrote', { text: suggestion.phrase })}</p>}
              {renderDetails(suggestion.phrase)}
              {context === 'job' && isExplicitJobRequirement(selected) && (
                <p className="font-medium text-text-primary">{t(`assistant.inList.${selected}`)}</p>
              )}
              {isPending && <p className="font-medium text-warning-text">{t('assistant.notSubmitted')}</p>}
            </div>
            {isSent ? (
              <p className="font-medium text-success-text">{t('assistant.sent')}</p>
            ) : needsChoice && !isAdded ? (
              <div className="flex flex-wrap gap-2">
                <Button type="button" onClick={() => accept('required')}>{t('assistant.addAs.required')}</Button>
                <Button type="button" onClick={() => accept('preferred')}>{t('assistant.addAs.preferred')}</Button>
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  disabled={isAdded}
                  onClick={() => accept(suggestion.requirement)}
                >{isAdded ? t('assistant.added') : t('assistant.add')}</Button>
                {context === 'job' && isAdded && (
                  <Button type="button" variant="secondary" onClick={() => accept(otherList)}>
                    {t(`assistant.moveTo.${otherList}`)}
                  </Button>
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
    <section className="rounded-md border border-text-secondary/20 bg-surface p-4" aria-label={t('assistant.label')}>
      <div className="flex flex-col gap-3">
        <div>
          <label htmlFor={`occupational-text-${context}`} className="text-base font-semibold text-text-primary">
            {t(`assistant.describe.${context}`)}
          </label>
          <p className="mt-1 text-sm text-text-secondary">
            {t('assistant.languages')}
          </p>
        </div>
        <textarea
          id={`occupational-text-${context}`}
          lang={text ? textLanguage(text) : undefined}
          rows={descriptionField ? 5 : 3}
          aria-invalid={Boolean(descriptionError)}
          aria-describedby={descriptionError ? `${id}-description-error` : undefined}
          {...(descriptionField ?? {
            value: draft,
            maxLength: 5000,
            onChange: (event) => setDraft(event.target.value),
          })}
          className="rounded-sm border border-text-secondary/30 bg-surface px-3 py-2 text-base text-text-primary focus:border-brand-primary"
        />
        {descriptionError && (
          <span id={`${id}-description-error`} role="alert" className="text-sm font-medium text-danger-text">
            {descriptionError}
          </span>
        )}
        {text.trim() && (
          <div className="rounded-sm bg-surface-muted p-3 text-sm text-text-secondary">
            <p className="font-medium text-text-primary">{t('assistant.preview')}</p>
            <p className="mt-1 whitespace-pre-wrap" lang={textLanguage(text)}>
              {text.trim()}
            </p>
            <p className="mt-2">
              {t('assistant.aiNotice')}
            </p>
            <label className="mt-2 flex items-start gap-2">
              <input
                type="checkbox"
                checked={privacyConfirmed}
                onChange={(event) => setPrivacyConfirmed(event.target.checked)}
              />
              <span>{t('assistant.privacyConfirm')}</span>
            </label>
            <p className="mt-1 text-xs">{t('assistant.privacyLimit')}</p>
          </div>
        )}
        <div><Button type="button" onClick={submit} disabled={isProcessing || !text.trim() || !privacyConfirmed}>{isProcessing ? t('assistant.processing') : t('assistant.submit')}</Button></div>
      </div>

      {error && <p role="alert" className="mt-3 text-sm font-medium text-danger-text">{error.text(t)}</p>}
      <div aria-live="polite">
        {isProcessing && (
          <p className="mt-3 text-sm text-text-secondary">
            {t('assistant.checking')} {isPreparing && `${t('assistant.starting')} `}
            {t('assistant.keepAdding')}
          </p>
        )}
        {result && (
          <div className="mt-4 flex flex-col gap-4">
            {result.provider_error && (
              <p className="text-sm text-text-secondary">
                {t(providerErrorKey(result.provider_error))} {t('assistant.textStillChecked')}
              </p>
            )}
            {!result.provider_error && result.semantic_retrieval === 'unavailable' && (
              <p className="text-sm text-text-secondary">
                {t('assistant.similarUnavailable')} {isPreparing && `${t('assistant.similarStarting')} `}
                {t('assistant.canStillAdd')}
              </p>
            )}
            {uncheckedConflicts && (
              <p className="text-sm text-text-secondary">{t('assistant.conflictsUnchecked')}</p>
            )}
            {localSuggestions.length > 0 && (
              <div>
                <h4 id={`${id}-local`} className={HEADING}>{t('assistant.local.title')}</h4>
                {renderSuggestions(localSuggestions, `${id}-local`)}
              </div>
            )}
            {escoSuggestions.length > 0 && (
              <div>
                <h4 id={`${id}-esco`} className={HEADING}>{t('assistant.esco.title')}</h4>
                <p className={NOTE}>{t('assistant.esco.body')}</p>
                {renderSuggestions(escoSuggestions, `${id}-esco`)}
              </div>
            )}
            {reviewOnly.length > 0 && (
              <div>
                <h4 id={`${id}-review`} className={HEADING}>{t('assistant.reviewOnly.title')}</h4>
                <p className={NOTE}>{t('assistant.reviewOnly.body')}</p>
                <ul aria-labelledby={`${id}-review`} className="mt-2 flex flex-col gap-2">
                  {reviewOnly.map((item) => (
                    <li key={item.key} className={PLAIN_ITEM}>
                      <StoredText>{item.label}</StoredText> · {item.why} (“{item.phrase}”)
                      {item.escoOnly && ` · ${t('assistant.reviewOnly.fromEsco')}`}
                      {renderDetails(item.phrase)}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {unresolved.length > 0 && (
              <div>
                <h4 id={`${id}-unresolved`} className={HEADING}>{t('assistant.unresolved.title')}</h4>
                <p className={NOTE}>
                  {unresolved.some((item) => item.canRequestReview)
                    ? t('assistant.unresolved.reviewHint')
                    : t('assistant.unresolved.body')}
                </p>
                {renderClaims(unresolved, `${id}-unresolved`)}
              </div>
            )}
            {negated.length > 0 && (
              <div>
                <h4 id={`${id}-negated`} className={HEADING}>{t('assistant.negated.title')}</h4>
                <p className={NOTE}>{t('assistant.negated.body')}</p>
                {renderClaims(negated, `${id}-negated`)}
              </div>
            )}
            {(result.occupation_suggestions ?? []).length > 0 && (
              <p className="text-sm text-text-secondary">
                {t('assistant.occupations')}{' '}
                {result.occupation_suggestions.map((item) => {
                  const relation = item.concept?.relation
                  const label = item.concept?.preferred_label ?? item.normalized_english
                  return relation && relation !== 'equivalent'
                    ? `${label} (${t(occupationRelationKey(relation))})`
                    : label
                }).join(', ')}
              </p>
            )}
            {result.validated_qualifications && result.validated_qualifications.length > 0 && (
              <p className="text-sm text-text-secondary">{t('assistant.qualifications')}</p>
            )}
            {!hasSuggestions && reviewOnly.length === 0 && unresolved.length === 0 && (
              <p className="text-sm text-text-secondary">{t('assistant.none')}</p>
            )}
          </div>
        )}
      </div>
    </section>
  )
}
