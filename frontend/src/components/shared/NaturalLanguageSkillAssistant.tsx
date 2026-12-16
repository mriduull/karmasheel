import { useState } from 'react'
import { analyzeOccupationalText } from '@/api/endpoints/taxonomy'
import { ApiError, toBannerMessage } from '@/api/errors'
import type { OccupationalRequirement, OccupationalTextAnalysisResult } from '@/types/taxonomy'
import { Button } from '@/components/primitives/Button'

interface Props {
  context: 'worker' | 'job'
  onAcceptSkill: (name: string, requirement: OccupationalRequirement) => void
}

export function NaturalLanguageSkillAssistant({ context, onAcceptSkill }: Props) {
  const [text, setText] = useState('')
  const [result, setResult] = useState<OccupationalTextAnalysisResult | null>(null)
  const [isProcessing, setIsProcessing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [accepted, setAccepted] = useState<Set<string>>(new Set())

  const submit = async () => {
    if (!text.trim()) return
    setIsProcessing(true)
    setError(null)
    setResult(null)
    setAccepted(new Set())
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
          requirement: item.requirement ?? (context === 'job' ? 'required' : 'claimed') as OccupationalRequirement,
          source: 'Local taxonomy',
        })),
        ...result.esco_skill_suggestions.map((item) => ({
          key: `esco-${item.concept_uri}`,
          name: item.preferred_label,
          requirement: item.requirement,
          source: 'ESCO only',
        })),
      ]
    : []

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
          onChange={(event) => setText(event.target.value)}
          className="rounded-sm border border-text-secondary/30 bg-surface px-3 py-2 text-base text-text-primary focus:border-brand-primary"
        />
        <div><Button type="button" onClick={submit} disabled={isProcessing || !text.trim()}>{isProcessing ? 'Processing…' : 'Suggest skills'}</Button></div>
      </div>

      {error && <p role="alert" className="mt-3 text-sm font-medium text-danger-text">{error}</p>}
      {result && (
        <div className="mt-4 flex flex-col gap-3" aria-live="polite">
          {result.provider_error && (
            <p className="text-sm text-text-secondary">AI processing is unavailable; known local terms were still checked.</p>
          )}
          {suggestions.length > 0 && (
            <div>
              <h4 className="text-sm font-semibold text-text-primary">Confirm skill suggestions</h4>
              <ul className="mt-2 flex flex-col gap-2">
                {suggestions.map((suggestion) => (
                  <li key={suggestion.key} className="flex flex-wrap items-center justify-between gap-2 rounded-sm bg-surface-muted p-2">
                    <span className="text-sm text-text-primary">{suggestion.name} · {suggestion.requirement} · {suggestion.source}</span>
                    <Button
                      type="button"
                      disabled={accepted.has(suggestion.key)}
                      onClick={() => {
                        onAcceptSkill(suggestion.name, suggestion.requirement)
                        setAccepted((current) => new Set(current).add(suggestion.key))
                      }}
                    >{accepted.has(suggestion.key) ? 'Added' : 'Add'}</Button>
                  </li>
                ))}
              </ul>
              {result.esco_skill_suggestions.length > 0 && (
                <p className="mt-2 text-xs text-text-secondary">ESCO-only suggestions are added as reviewable text and do not create local taxonomy records.</p>
              )}
            </div>
          )}
          {result.occupation_suggestions.length > 0 && (
            <p className="text-sm text-text-secondary">Occupations: {result.occupation_suggestions.map((item) => item.concept?.preferred_label ?? item.normalized_english).join(', ')}</p>
          )}
          {result.unresolved_terms.length > 0 && (
            <p className="text-sm text-text-secondary">Needs manual review: {result.unresolved_terms.join(', ')}</p>
          )}
          {suggestions.length === 0 && result.unresolved_terms.length === 0 && (
            <p className="text-sm text-text-secondary">No skills were suggested. Add them manually below.</p>
          )}
        </div>
      )}
    </section>
  )
}
