import { useEffect, useId, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { inferJobTaxonomy } from '@/api/endpoints/taxonomy'
import { ApiError, toBannerMessage } from '@/api/errors'
import { Button } from '@/components/primitives/Button'
import type { SkillMatchSuggestion, SkillTagSummary } from '@/types/skill'

export const MAX_SKILL_PHRASES = 20

interface Props {
  terms: string[]
  onSelect: (term: string, skill: SkillTagSummary) => void
  onReject: (term: string) => void
}

export function WorkerSkillSuggestions({ terms, onSelect, onReject }: Props) {
  const [debouncedTerms, setDebouncedTerms] = useState<string[]>([])
  useEffect(() => {
    const timeout = window.setTimeout(() => setDebouncedTerms(terms), 350)
    return () => window.clearTimeout(timeout)
  }, [terms])

  // Key by the current chips immediately so removed phrases cannot be acted
  // on while the next preview is waiting for its debounce timer.
  const preview = useQuery({
    queryKey: ['taxonomy', 'infer-worker-skills', terms],
    queryFn: ({ signal }) => inferJobTaxonomy({
      title: '',
      description: '',
      required_skills: terms,
      preferred_skills: [],
    }, signal),
    enabled: terms === debouncedTerms && terms.length <= MAX_SKILL_PHRASES,
    retry: false,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  })

  if (terms.length > MAX_SKILL_PHRASES) {
    return <p role="alert">Save up to {MAX_SKILL_PHRASES} new skill phrases at a time.</p>
  }
  if (preview.isPending) {
    return <p role="status" className="text-sm text-text-secondary">Checking skill matches…</p>
  }
  if (preview.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-danger-text">
        <span>
          {preview.error instanceof ApiError && preview.error.status === 429
            ? toBannerMessage(preview.error)
            : 'Skill matches could not be checked. You can still choose a skill manually or save.'}
        </span>
        <Button variant="secondary" onClick={() => preview.refetch()}>Try again</Button>
      </div>
    )
  }

  const matches = new Map(
    [...preview.data.matched_terms, ...preview.data.suggested_terms]
      .filter((match) => match.source === 'required_skill')
      .map((match) => [match.term, match]),
  )
  return (
    <div aria-live="polite" className="flex flex-col gap-3">
      {terms.map((term) => {
        const match = matches.get(term)
        const choices = match ? [
          {
            id: match.skill_id,
            name: match.skill_name,
            category: match.category_name,
            subcategory: match.subcategory_name,
            confidence: match.confidence,
          },
          ...match.suggestions.filter((skill) => skill.id !== match.skill_id),
        ] : []
        return (
          <SkillChoices
            key={term}
            term={term}
            choices={choices}
            confident={match?.is_confident_match}
            onSelect={(skill) => onSelect(term, skill)}
            onReject={() => onReject(term)}
          />
        )
      })}
    </div>
  )
}

interface ChoiceProps {
  term: string
  choices: SkillMatchSuggestion[]
  confident?: boolean
  onSelect: (skill: SkillTagSummary) => void
  onReject?: () => void
}

export function SkillChoices({ term, choices, confident, onSelect, onReject }: ChoiceProps) {
  const reviewHintId = useId()
  return (
    <section aria-label={`Skill matches for ${term}`} className="rounded-md border border-text-secondary/20 p-3">
      <h3 className="break-words text-base font-semibold text-text-primary">
        {choices.length === 0 ? 'No close match' : confident ? 'Best match' : 'Possible matches'} for &ldquo;{term}&rdquo;
      </h3>
      {choices.length > 0 && (
        <ul className="mt-2 flex flex-col gap-2">
          {choices.map((skill, index) => (
            <li key={skill.id}>
              {index === 1 && confident && (
                <p className="mb-2 mt-1 text-sm font-semibold text-text-secondary">Other matches</p>
              )}
              <Button
                variant={index === 0 && confident ? 'primary' : 'secondary'}
                className="w-full justify-between py-2 text-left"
                onClick={() => onSelect(skill)}
              >
                <span className="min-w-0 break-words">
                  Use {skill.name}
                  <span className="block text-sm font-normal">
                    {skill.category && `${skill.category} → `}{skill.subcategory}
                  </span>
                </span>
                <span className="shrink-0 text-sm">{Math.round(skill.confidence)}% match</span>
              </Button>
            </li>
          ))}
        </ul>
      )}
      {onReject && (
        <div className="mt-2 flex flex-wrap items-center gap-x-3">
          <button
            type="button"
            className="min-h-touch text-left text-sm font-semibold text-brand-primary underline"
            aria-describedby={reviewHintId}
            onClick={onReject}
          >
            Not the job I was looking for
          </button>
          <p id={reviewHintId} className="text-sm text-text-secondary">
            Send this phrase for review when you save.
          </p>
        </div>
      )}
    </section>
  )
}
