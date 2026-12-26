import { Trans, useTranslation } from 'react-i18next'
import { ConfirmDialog } from '@/components/primitives/ConfirmDialog'
import type { Application } from '@/types/application'
import { textLanguage } from '@/i18n/language'

interface WithdrawConfirmDialogProps {
  application: Application | null
  isSubmitting: boolean
  error?: string | null
  onConfirm: () => void
  onCancel: () => void
}

/**
 * `application === null` means closed — `ConfirmDialog` itself renders
 * nothing in that case. Copy is accurate to the real backend constraint:
 * `unique_application_per_worker_job` blocks a new application to the
 * same job regardless of the old one's status, so withdrawing really
 * does rule out reapplying (matches the F2 restriction on building a
 * reapply flow).
 */
export function WithdrawConfirmDialog({
  application,
  isSubmitting,
  error,
  onConfirm,
  onCancel,
}: WithdrawConfirmDialogProps) {
  const { t } = useTranslation()
  return (
    <ConfirmDialog
      isOpen={application !== null}
      title={t('applications.withdrawDialog.title')}
      description={
        <Trans
          i18nKey="applications.withdrawDialog.body"
          values={{ title: application?.job_title ?? '' }}
          components={{
            job: (
              <strong className="text-text-primary" lang={textLanguage(application?.job_title ?? '')} />
            ),
          }}
        />
      }
      confirmLabel={t('applications.withdrawDialog.confirm')}
      cancelLabel={t('applications.withdrawDialog.cancel')}
      confirmVariant="danger"
      isConfirming={isSubmitting}
      error={error}
      onConfirm={onConfirm}
      onCancel={onCancel}
    />
  )
}
