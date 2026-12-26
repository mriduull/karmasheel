import { Trans, useTranslation } from 'react-i18next'
import type { SkillMatchMethod } from '@/types/skill'
import type { JobTaxonomyMatchedTerm } from '@/types/taxonomy'
import { StoredText } from '@/components/primitives/StoredText'
import { textLanguage } from '@/i18n/language'

/** How the phrase was matched. Any other method gets the plain sentence. */
const EXPLANATION: Partial<
  Record<SkillMatchMethod, `skills.inference.entered${'Alias' | 'Reordered' | 'Typo'}`>
> = {
  exact_alias: 'skills.inference.enteredAlias',
  token_match: 'skills.inference.enteredReordered',
  fuzzy: 'skills.inference.enteredTypo',
}

interface JobSkillInferenceResultsProps {
  matches: JobTaxonomyMatchedTerm[]
  selectedSubcategoryId: number | null
  onSelectSkill?: (match: JobTaxonomyMatchedTerm, skillName: string) => void
}

export function JobSkillInferenceResults({ matches, selectedSubcategoryId, onSelectSkill }: JobSkillInferenceResultsProps) {
  const { t } = useTranslation()
  if (matches.length === 0) return null

  return (
    <div className="flex flex-col gap-2" aria-label={t('skills.inference.label')}>
      {matches.map((match) => {
        const alternatives = match.suggestions.filter((suggestion) => suggestion.id !== match.skill_id)
        const differsFromSelected = selectedSubcategoryId !== null && match.subcategory !== selectedSubcategoryId

        return (
          <details
            key={`${match.source}-${match.term}-${match.skill_id}`}
            className="rounded-md border border-success-text/20 bg-success-bg p-3 text-success-text"
          >
            <summary className="cursor-pointer font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-primary">
              {match.is_confident_match
                ? match.skill_name
                : t('skills.inference.possible', { skill: match.skill_name })}
              <span className="ml-2 text-sm font-normal">{t('skills.inference.howMatched')}</span>
            </summary>
            <div className="mt-3 flex flex-col gap-2 text-sm">
              <p>
                <Trans
                  i18nKey={EXPLANATION[match.method] ?? 'skills.inference.entered'}
                  values={{
                    term: match.term,
                    skill: match.skill_name,
                    percent: Math.round(match.confidence),
                  }}
                  components={{
                    term: <strong lang={textLanguage(match.term)} />,
                    skill: <strong lang={textLanguage(match.skill_name)} />,
                  }}
                />
              </p>
              {!match.is_confident_match && onSelectSkill && (
                <button
                  type="button"
                  className="min-h-touch self-start rounded-sm bg-brand-primary px-4 font-semibold text-white hover:bg-brand-primary-hover"
                  onClick={() => onSelectSkill(match, match.skill_name)}
                >
                  {t('skills.use', { skill: match.skill_name })}
                </button>
              )}
              <p>
                <Trans
                  i18nKey="skills.inference.taxonomy"
                  values={{ category: match.category_name, subcategory: match.subcategory_name }}
                  components={{ path: <strong lang={textLanguage(match.category_name)} /> }}
                />
              </p>
              {differsFromSelected && (
                <p role="status" className="font-medium text-warning-text">
                  {t('skills.inference.differentSubcategory')}
                </p>
              )}
              {alternatives.length > 0 && (
                <div>
                  <p className="font-semibold">{t('skills.inference.others')}</p>
                  <ul className="mt-1 flex flex-wrap gap-2">
                    {alternatives.map((suggestion) => (
                      <li key={suggestion.id}>
                        <button
                          type="button"
                          className="min-h-touch rounded-full bg-surface px-3 py-1 font-medium text-text-primary hover:bg-surface-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-primary"
                          onClick={() => onSelectSkill?.(match, suggestion.name)}
                          aria-label={t('skills.inference.useSuggested', { skill: suggestion.name })}
                        >
                          <StoredText>
                            {`${suggestion.name} (${Math.round(suggestion.confidence)}%)`}
                          </StoredText>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </details>
        )
      })}
    </div>
  )
}
