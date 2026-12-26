import { useTranslation } from 'react-i18next'
import { SkillChipList } from './SkillChipList'
import type { WorkerCandidate } from '@/types/job'
import { StoredText } from '@/components/primitives/StoredText'

interface CandidateCardProps {
  candidate: WorkerCandidate
}

/**
 * Deliberately simpler than `RecommendationCard` — no score bars, no
 * ranking, no "why this match" breakdown, because `WorkerCandidateSerializer`
 * carries none of that (`jobs/views.py:JobCandidatesView` is a coarse,
 * unscored pre-filter, not a ranking). Never synthesize a score here.
 */
export function CandidateCard({ candidate }: CandidateCardProps) {
  const { t } = useTranslation()
  return (
    <div className="flex flex-col gap-2 rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card">
      <p className="text-lg font-semibold text-text-primary">
        <StoredText>{candidate.display_name || candidate.username}</StoredText>
      </p>
      <p className="text-sm text-text-secondary">
        {t('recommendations.workers.experience', { count: candidate.experience_years })} ·{' '}
        {candidate.is_available
          ? t('recommendations.workers.available')
          : t('recommendations.workers.notAvailable')}
      </p>
      {candidate.expected_wage && (
        <p className="text-sm text-text-secondary">
          {t('recommendations.workers.expects', { amount: candidate.expected_wage })}
        </p>
      )}
      <SkillChipList skills={candidate.skills} />
    </div>
  )
}
