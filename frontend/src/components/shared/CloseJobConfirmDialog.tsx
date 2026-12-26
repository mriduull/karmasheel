import { Trans, useTranslation } from 'react-i18next'
import { ConfirmDialog } from '@/components/primitives/ConfirmDialog'
import type { EmployerJobPost } from '@/types/job'
import { TransText } from '@/components/primitives/TransText'

interface CloseJobConfirmDialogProps {
  job: EmployerJobPost | null
  isSubmitting: boolean
  error?: string | null
  onConfirm: () => void
  onCancel: () => void
}

/** `job === null` means closed — `ConfirmDialog` itself renders nothing
 * in that case. Copy is accurate to the real backend constraint:
 * `JobPostSerializer.validate_status` rejects `CLOSED -> ACTIVE`, so
 * closing really is one-way — there is no reopen action anywhere in this
 * app. */
export function CloseJobConfirmDialog({
  job,
  isSubmitting,
  error,
  onConfirm,
  onCancel,
}: CloseJobConfirmDialogProps) {
  const { t } = useTranslation()
  return (
    <ConfirmDialog
      isOpen={job !== null}
      title={t('jobs.closeDialog.title')}
      description={
        <Trans
          i18nKey="jobs.closeDialog.body"
          components={{
            job: <TransText as="strong" className="text-text-primary" text={job?.title ?? ''} />,
          }}
        />
      }
      confirmLabel={t('jobs.closeDialog.confirm')}
      cancelLabel={t('jobs.closeDialog.cancel')}
      confirmVariant="danger"
      isConfirming={isSubmitting}
      error={error}
      onConfirm={onConfirm}
      onCancel={onCancel}
    />
  )
}
