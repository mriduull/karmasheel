import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { computeProfileReadiness } from '@/lib/profileReadiness'
import type { WorkerProfile } from '@/types/profile'

export function ProfileReadinessBanner({ profile }: { profile: WorkerProfile }) {
  const { t } = useTranslation()
  const readiness = computeProfileReadiness(profile)

  if (readiness.isReady) {
    return (
      <div role="status" className="rounded-md bg-success-bg p-4 text-success-text">
        <p className="font-semibold">{t('profile.readiness.ready')}</p>
        {readiness.suggestions.length > 0 && (
          <p className="mt-1 text-sm">
            <Trans
              i18nKey="profile.readiness.suggest"
              values={{
                items: readiness.suggestions
                  .map((item) => t(`profile.readiness.item.${item}`))
                  .join(t('profile.readiness.and')),
              }}
              components={{ page: <Link to="/worker/profile" className="font-semibold underline" /> }}
            />
          </p>
        )}
      </div>
    )
  }

  return (
    <div role="status" className="rounded-md bg-warning-bg p-4 text-warning-text">
      <p className="font-semibold">{t('profile.readiness.notReady')}</p>
      <p className="mt-1 text-sm">
        <Trans
          i18nKey="profile.readiness.missing"
          values={{
            items: readiness.missingRequired.map((item) => t(`profile.readiness.item.${item}`)).join(', '),
          }}
          components={{ page: <Link to="/worker/profile" className="font-semibold underline" /> }}
        />
      </p>
    </div>
  )
}
