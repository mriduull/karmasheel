import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronUp } from 'lucide-react'
import { MatchScoreBadge } from './MatchScoreBadge'
import { MutualFitBadge } from './MutualFitBadge'
import { ReasonsList } from './ReasonsList'
import { WarningsList } from './WarningsList'
import { ScoreBar } from './ScoreBar'
import { SkillChipList } from './SkillChipList'
import type { MatchExplanation } from '@/types/recommendation'

interface RecommendationCardProps {
  /** Left out where the order says less, such as without a known distance. */
  rank?: number
  result: MatchExplanation
  score: number
  /** What `score` and the mutual fit leave out. */
  leavesOut?: 'distance' | 'travel'
  /** Every score that was worked out, never just the total: "explainable" is the whole
   * point of this engine. `null` is unknown and never shown as 0. */
  scores: { label: string; score: number | null }[]
  /** The distance, or what a worker confirmed about it. */
  travel?: ReactNode
  /** More about the score, shown with the details. */
  scoreNote?: string
  /** Subject-specific identity block (job title + link, or worker
   * username + skills) — kept as a slot so this one card is reused
   * verbatim for worker-to-job, job-to-worker, and near-miss jobs
   * (design spec §11/§12/§19.2), each with a different subject shape. */
  header: ReactNode
  /** Subject-specific action row (e.g. the worker's Apply action) — omitted
   * entirely for subjects with no action (job-to-worker recommendations
   * have none; there is no "invite to apply" endpoint). */
  footer?: ReactNode
}

/**
 * One ranked recommendation, with an expandable "Why this match?" score
 * breakdown (design spec §11). It knows no response format: jobs and workers come
 * with different scores, see `JobRecommendationCard` and pages/employer/Recommendations.tsx.
 */
export function RecommendationCard({
  rank,
  result,
  score,
  leavesOut,
  scores,
  travel,
  scoreNote,
  header,
  footer,
}: RecommendationCardProps) {
  const { t } = useTranslation()
  const [expanded, setExpanded] = useState(false)

  return (
    <div className="rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card">
      <div className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 flex-1 gap-3">
          {rank !== undefined && (
            <span className="shrink-0 text-sm font-semibold text-text-secondary" aria-hidden="true">
              #{rank}
            </span>
          )}
          <div className="min-w-0 flex-1">{header}</div>
        </div>
        <MatchScoreBadge score={score} leavesOut={leavesOut} />
      </div>

      {travel && <div className="mt-2">{travel}</div>}

      <button
        type="button"
        onClick={() => setExpanded((current) => !current)}
        aria-expanded={expanded}
        className="mt-3 inline-flex min-h-touch items-center gap-1 text-sm font-semibold text-brand-primary hover:underline"
      >
        {expanded ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
        {expanded ? t('match.hideDetails') : t('match.why')}
      </button>

      {expanded && (
        <div className="mt-3 flex flex-col gap-4 border-t border-text-secondary/10 pt-3">
          <div className="flex flex-col gap-3">
            {scores.map(({ label, score }) => (
              <ScoreBar key={label} label={label} score={score} />
            ))}
          </div>
          {scoreNote && <p className="text-sm text-text-secondary">{scoreNote}</p>}

          <div>
            <p className="text-sm font-semibold text-text-primary">
              {t('match.requiredMatched', {
                matched: result.skill.matched_required_skills.length,
                coverage: Math.round(result.skill.required_skill_coverage),
              })}
            </p>
            {result.skill.matched_required_skills.length > 0 && (
              <div className="mt-1">
                <SkillChipList skills={result.skill.matched_required_skills} />
              </div>
            )}
            {result.skill.missing_required_skills.length > 0 && (
              <div className="mt-2">
                <p className="text-sm text-text-secondary">{t('match.missingRequired')}</p>
                <SkillChipList skills={result.skill.missing_required_skills} />
              </div>
            )}
          </div>

          <MutualFitBadge score={result.reciprocal_preference_score} withoutTravel={leavesOut !== undefined} />
          <ReasonsList reasons={result.reasons} codes={result.reason_codes} />
          <WarningsList warnings={result.warnings} codes={result.warning_codes} />
        </div>
      )}

      {footer && <div className="mt-4">{footer}</div>}
    </div>
  )
}
