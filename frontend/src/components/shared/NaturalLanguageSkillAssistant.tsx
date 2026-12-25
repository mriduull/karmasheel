import { useState } from 'react'
import { analyzeOccupationalText } from '@/api/endpoints/taxonomy'
import { ApiError, toBannerMessage } from '@/api/errors'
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

interface Props {
  context: 'worker' | 'job'
  /** `escoOnly` names have no local skill: send them for review, never match them automatically. */
  onAcceptSkill: (name: string, requirement: OccupationalRequirement, escoOnly: boolean) => void
  /** Where the form already has this skill, if anywhere. The form is the only record of what was added. */
  selectedAs?: (name: string) => OccupationalRequirement | null
}

export function NaturalLanguageSkillAssistant({ context, onAcceptSkill, selectedAs = () => null }: Props) {
  const [text, setText] = useState('')
  const [result, setResult] = useState<OccupationalTextAnalysisResult | null>(null)
  const [isProcessing, setIsProcessing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [privacyConfirmed, setPrivacyConfirmed] = useState(false)

  const submit = async () => {
    if (!text.trim() || !privacyConfirmed) return
    setIsProcessing(true)
    setError(null)
    setResult(null)
    try {
      setResult(await analyzeOccupationalText(text.trim(), context))
    } catch (requestError) {
      const message =
        requestError instanceof ApiError
          ? toBannerMessage(requestError)
          : 'The description could not be processed.'
      setError(`${message} You can still add skills manually.`)
    } finally {
      setIsProcessing(false)
    }
  }

  const suggestions = result
    ? [
        ...result.local_skill_suggestions.map((item) => ({
          key: `local-${item.id}`,
          name: item.name,
          requirement: item.requirement ?? (context === 'job' ? 'unspecified' : 'claimed') as OccupationalRequirement,
          source: 'Local taxonomy',
          escoOnly: false,
        })),
        ...result.esco_skill_suggestions.filter((item) => item.confirmation_eligible).map((item) => ({
          key: `esco-${item.concept_uri}`,
          name: item.preferred_label,
          requirement: item.requirement,
          source: 'ESCO only',
          escoOnly: true,
        })),
      ]
    : []

  const confirmableIds = new Set(result?.local_skill_suggestions.map((item) => item.id))
  const reviewOnly = (result?.local_skill_review_suggestions ?? []).filter((item) => !confirmableIds.has(item.id))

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
      {result && (
        <div className="mt-4 flex flex-col gap-3" aria-live="polite">
          {result.provider_error && (
            <p className="text-sm text-text-secondary">AI processing is unavailable; known local terms were still checked.</p>
          )}
          {!result.provider_error && result.semantic_retrieval === 'unavailable' && (
            <p className="text-sm text-text-secondary">Some similar-skill suggestions are unavailable right now. You can still add skills manually.</p>
          )}
          {suggestions.length > 0 && (
            <div>
              <h4 className="text-sm font-semibold text-text-primary">Confirm skill suggestions</h4>
              <ul className="mt-2 flex flex-col gap-2">
                {suggestions.map((suggestion) => {
                  const selected = selectedAs(suggestion.name)
                  const isAdded = selected !== null
                  const accept = (requirement: OccupationalRequirement) =>
                    onAcceptSkill(suggestion.name, requirement, suggestion.escoOnly)
                  const otherList = selected === 'required' ? 'preferred' : 'required'
                  const needsChoice = context === 'job' && !isExplicitJobRequirement(suggestion.requirement)
                  return (
                  <li key={suggestion.key} className="flex flex-wrap items-center justify-between gap-2 rounded-sm bg-surface-muted p-2">
                    <span className="text-sm text-text-primary">{suggestion.name} · {needsChoice ? 'requirement not specified' : suggestion.requirement} · {suggestion.source}</span>
                    {needsChoice && !isAdded ? (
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
              {result.esco_skill_suggestions.length > 0 && (
                <p className="mt-2 text-xs text-text-secondary">ESCO-only suggestions are added as reviewable text and do not create local taxonomy records.</p>
              )}
            </div>
          )}
          {reviewOnly.length > 0 && (
            <div>
              <h4 id={`review-only-skills-${context}`} className="text-sm font-semibold text-text-primary">Similar skills, for review only</h4>
              <p className="mt-1 text-sm text-text-secondary">These do not match exactly, so they are not added for you. If one is right, add it manually below.</p>
              <ul aria-labelledby={`review-only-skills-${context}`} className="mt-2 flex flex-col gap-2">
                {reviewOnly.map((item) => (
                  <li key={`${item.id}-${item.input_phrase}`} className="rounded-sm border border-text-secondary/20 p-2 text-sm text-text-primary">
                    {item.name} · {RELATION_LABELS[item.relation] ?? RELATION_LABELS.related} (“{item.input_phrase}”)
                  </li>
                ))}
              </ul>
            </div>
          )}
          {result.occupation_suggestions.length > 0 && (
            <p className="text-sm text-text-secondary">Occupational suggestions (not verified identities): {result.occupation_suggestions.map((item) => item.concept?.preferred_label ?? item.normalized_english).join(', ')}</p>
          )}
          {result.esco_skill_suggestions.some((item) => !item.confirmation_eligible) && (
            <p className="text-sm text-text-secondary">Some broader, narrower, or related ESCO concepts need manual review and cannot be added as equivalent skills.</p>
          )}
          {result.validated_qualifications && result.validated_qualifications.length > 0 && (
            <p className="text-sm text-text-secondary">Qualifications or authorizations were detected for review; they are not verified credentials or skill assignments.</p>
          )}
          {result.unresolved_terms.length > 0 && (
            <p className="text-sm text-text-secondary">Needs manual review: {result.unresolved_terms.join(', ')}</p>
          )}
          {suggestions.length === 0 && reviewOnly.length === 0 && result.unresolved_terms.length === 0 && (
            <p className="text-sm text-text-secondary">No skills were suggested. Add them manually below.</p>
          )}
        </div>
      )}
    </section>
  )
}
