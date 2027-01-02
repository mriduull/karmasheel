import { displayNumber } from '@/i18n/digits'
import { useId, useRef, useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import type { WorkerSkillMatch } from '@/types/profile'
import type { SkillTagSummary } from '@/types/skill'
import { Button } from '@/components/primitives/Button'
import { ManualSkillPicker } from './ManualSkillPicker'
import { StoredText } from '@/components/primitives/StoredText'
import { TransText } from '@/components/primitives/TransText'
import { taxonomyName } from '@/i18n/taxonomy'

interface SkillMatchReviewProps {
  match: WorkerSkillMatch
  onAccept: () => void
  onChoose: (skill: SkillTagSummary) => void
  onRequestReview: () => void
  reviewLabel?: string
}

export function SkillMatchReview({
  match,
  onAccept,
  onChoose,
  onRequestReview,
  reviewLabel,
}: SkillMatchReviewProps) {
  const { t } = useTranslation()
  const [showManualPicker, setShowManualPicker] = useState(false)
  const manualPickerId = useId()
  const manualPickerToggleRef = useRef<HTMLButtonElement>(null)
  const matchedSkill = match.matched_skill

  if (!matchedSkill) return null

  const alternatives = match.suggestions.filter((skill) => skill.id !== matchedSkill.id)
  const confidence = Math.round(match.confidence)

  return (
    <section
      aria-label={t('skills.review.label', { term: match.input_term })}
      className="flex flex-col gap-3 rounded-md bg-neutral-status-bg p-4 text-neutral-status-text"
    >
      <div>
        <h3 className="text-base font-semibold">{t('skills.review.title')}</h3>
        <p className="mt-1 text-sm">
          <Trans
            i18nKey={
              match.method === 'fuzzy' || match.method === 'token_match'
                ? 'skills.review.matchedPercent'
                : 'skills.review.matched'
            }
            values={{ percent: confidence }}
            components={{
              term: <TransText text={match.input_term} />,
              skill: <TransText as="strong" text={taxonomyName(t, matchedSkill)} />,
            }}
          />
        </p>
      </div>

      {alternatives.length > 0 && (
        <div>
          <p className="text-sm font-semibold">{t('skills.review.similar')}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {alternatives.map((skill) => (
              <Button
                key={skill.id}
                type="button"
                variant="secondary"
                onClick={() => onChoose(skill)}
              >
                <StoredText>{`${taxonomyName(t, skill)} (${displayNumber(t, Math.round(skill.confidence))}%)`}</StoredText>
              </Button>
            ))}
          </div>
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <Button type="button" onClick={onAccept}>
          {t('skills.review.keep')}
        </Button>
        <Button
          ref={manualPickerToggleRef}
          type="button"
          variant="secondary"
          aria-expanded={showManualPicker}
          aria-controls={manualPickerId}
          onClick={() => setShowManualPicker((current) => !current)}
        >
          {t('skills.review.chooseAnother')}
        </Button>
        <Button type="button" variant="secondary" onClick={onRequestReview}>
          {reviewLabel ?? t('skills.review.sendForReview')}
        </Button>
      </div>

      {showManualPicker && (
        <ManualSkillPicker
          id={manualPickerId}
          onSelect={onChoose}
          onCancel={() => {
            setShowManualPicker(false)
            manualPickerToggleRef.current?.focus()
          }}
        />
      )}
    </section>
  )
}
