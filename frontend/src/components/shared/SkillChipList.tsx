import { useTranslation } from 'react-i18next'
import { textLanguage } from '@/i18n/language'
import { taxonomyName } from '@/i18n/taxonomy'
import { StatusBadge } from '@/components/primitives/StatusBadge'
import type { SkillTagSummary } from '@/types/job'

interface SkillChipListProps {
  skills: SkillTagSummary[]
}

/** Plain neutral chips — color is reserved for status semantics
 * elsewhere, so required-vs-preferred is distinguished by the section
 * heading text, not by chip color. */
export function SkillChipList({ skills }: SkillChipListProps) {
  const { t } = useTranslation()

  if (skills.length === 0) {
    return <p className="text-sm text-text-secondary">{t('match.noSkills')}</p>
  }

  return (
    <div className="flex flex-wrap gap-2">
      {skills.map((skill) => (
        <StatusBadge key={skill.id} tone="neutral">
          <span lang={textLanguage(taxonomyName(t, skill))}>{taxonomyName(t, skill)}</span>
        </StatusBadge>
      ))}
    </div>
  )
}
