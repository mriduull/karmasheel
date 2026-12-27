import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { MissingSkillAdvisory } from '@/types/recommendation'
import { StoredText } from '@/components/primitives/StoredText'
import { TransText } from '@/components/primitives/TransText'
import { serverText } from '@/i18n/messages'
import { taxonomyName } from '@/i18n/taxonomy'

interface MissingSkillRowProps {
  advisory: MissingSkillAdvisory
  /** Job titles for `advisory.job_ids`, built once from the same
   * `near_miss_jobs` array the advisory response already returned — no
   * extra request per row. Falls back to "Job #<id>" only if a job id
   * somehow isn't present in that map (shouldn't happen in practice, since
   * `job_ids` is always derived from `near_miss_jobs` server-side). */
  jobTitleById: Map<number, string>
}

/** One ranked missing-skill suggestion, phrased as a sentence rather than a
 * table cell (design spec §12): "**Skill** — needed for N job(s) you're
 * close to qualifying for," with links to the specific jobs it would help
 * unlock. */
export function MissingSkillRow({ advisory, jobTitleById }: MissingSkillRowProps) {
  const { t } = useTranslation()
  const { verified_count: verified = 0, not_verified_count: notVerified = 0 } = advisory
  // The API says in its own words that the numbers are only of the jobs it checked.
  const isPartial = advisory.reason_code?.code === 'advisory_learn_skill_checked'
  return (
    <div className="rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card">
      <p className="text-base text-text-primary">
        {isPartial ? (
          <TransText as="span" text={serverText(t, advisory.reason ?? '', advisory.reason_code)} />
        ) : (
          <Trans
            i18nKey="recommendations.opportunities.neededFor"
            count={advisory.missing_frequency}
            components={{
              skill: <TransText as="span" className="font-semibold" text={taxonomyName(t, advisory.skill)} />,
            }}
          />
        )}
      </p>
      {notVerified > 0 && (
        <p className="mt-1 text-sm text-text-secondary">
          {t('recommendations.opportunities.groupCounts', { verified, notVerified })}
        </p>
      )}
      {advisory.job_ids.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1">
          {advisory.job_ids.map((jobId) => (
            <Link
              key={jobId}
              to={`/jobs/${jobId}`}
              className="text-sm font-semibold text-brand-primary hover:underline"
            >
              <StoredText>
                {jobTitleById.get(jobId) ?? t('recommendations.opportunities.jobNumber', { id: jobId })}
              </StoredText>
            </Link>
          ))}
        </div>
      )}
    </div>
  )
}
