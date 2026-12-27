import { forwardRef, useId, useImperativeHandle, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { X } from 'lucide-react'
import { skillPhraseKey, skillPhraseSchema } from '@/validation/workerProfile'
import { includesSkill } from '@/lib/skillNames'
import { Button } from '@/components/primitives/Button'
import { textLanguage } from '@/i18n/language'
import { fieldErrorText } from '@/i18n/messages'
import { validationKey } from '@/i18n/messages'

interface SkillChipInputProps {
  label: string
  hint?: string
  value: string[]
  onChange: (next: string[]) => void
  /** Names that will be sent for review on save instead of being matched to a skill. */
  reviewOnly?: string[]
  /** How to show a value. The value itself is what the form sends. */
  valueLabel?: (value: string) => string
}

export interface SkillChipInputHandle {
  commitDraft: () => string[] | null
  clearDraft: () => void
}

/**
 * Free-text skill entry, one phrase at a time, as removable chips —
 * `skill_input` (`profiles/serializers.py:WorkerProfileSerializer`)
 * accepts English or Romanized-Nepali phrases, resolved server-side on
 * save (never validated as a "real" skill client-side, since there is no
 * alias-list endpoint to check against).
 */
export const SkillChipInput = forwardRef<SkillChipInputHandle, SkillChipInputProps>(
  function SkillChipInput({ label, hint, value, onChange, reviewOnly = [], valueLabel = (skill) => skill }, ref) {
  const { t } = useTranslation()
    const pendingReview = value.filter((skill) => includesSkill(reviewOnly, skill))
    const [draft, setDraft] = useState('')
    const [error, setError] = useState<string | null>(null)
    const inputId = useId()
    const errorId = `${inputId}-error`
    const hintId = hint ? `${inputId}-hint` : undefined

    const commitDraft = () => {
      const result = skillPhraseSchema.safeParse(draft)

      if (!result.success) {
        setError(result.error.issues[0]?.message ?? validationKey('validation.skillRequired'))
        return null
      }

      const key = skillPhraseKey(result.data)
      if (value.some((existing) => skillPhraseKey(existing) === key)) {
        setError(validationKey('validation.skillAlreadyAdded'))
        return null
      }

      const next = [...value, result.data]
      onChange(next)
      setDraft('')
      setError(null)
      return next
    }

    const commitDraftIfPresent = () => {
      if (!draft.trim()) {
        setError(null)
        return value
      }

      return commitDraft()
    }

    useImperativeHandle(ref, () => ({
      commitDraft: commitDraftIfPresent,
      clearDraft: () => {
        setDraft('')
        setError(null)
      },
    }))

    const addDraft = () => {
      commitDraft()
    }

    const removeAt = (index: number) => {
      onChange(value.filter((_, i) => i !== index))
    }

    const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
      if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
        event.preventDefault()
        addDraft()
      }
    }

    return (
      <div className="flex flex-col gap-2">
        <label htmlFor={inputId} className="text-base font-semibold text-text-primary">
          {label}
        </label>
        {hint && (
          <span id={hintId} className="text-sm text-text-secondary">
            {hint}
          </span>
        )}

        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            id={inputId}
            type="text"
            value={draft}
            onChange={(event) => {
              setDraft(event.target.value)
              if (error) setError(null)
            }}
            onKeyDown={handleKeyDown}
            aria-describedby={[hintId, error ? errorId : null].filter(Boolean).join(' ') || undefined}
            aria-invalid={Boolean(error)}
            placeholder={t('skills.placeholder')}
            className="min-h-touch flex-1 rounded-sm border border-text-secondary/30 bg-surface px-3 text-base text-text-primary focus:border-brand-primary"
          />
          <Button type="button" variant="secondary" onClick={addDraft}>
            {t('skills.add')}
          </Button>
        </div>

        {error && (
          <span id={errorId} role="alert" className="text-sm font-medium text-danger-text">
            {fieldErrorText(t, error)}
          </span>
        )}

        {value.length > 0 && (
          <ul className="flex flex-wrap gap-2" aria-label={t('skills.waitingToSave', { label })}>
            {value.map((skill, index) => (
              <li key={skill} className="flex items-center gap-1 rounded-sm bg-surface-muted px-2 py-1">
                <span className="text-sm text-text-primary" lang={textLanguage(valueLabel(skill))}>
                  {valueLabel(skill)}
                </span>
                <button
                  type="button"
                  onClick={() => removeAt(index)}
                  aria-label={t('skills.remove', { skill: valueLabel(skill) })}
                  className="flex min-h-touch min-w-touch items-center justify-center rounded-sm text-text-secondary hover:text-danger-text"
                >
                  <X size={16} aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        )}
        {pendingReview.length > 0 && (
          <p className="text-sm text-text-secondary">
            {t('skills.pendingReview', {
              skills: pendingReview.map((skill) => `“${skill}”`).join(', '),
            })}
          </p>
        )}
      </div>
    )
  },
)
