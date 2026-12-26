import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { updateApplicationStatus } from '@/api/endpoints/applications'
import { failureMessage } from '@/api/errors'
import { jobApplicationsQueryKey } from '@/hooks/useJobApplications'
import { Button } from '@/components/primitives/Button'
import { ConfirmDialog } from '@/components/primitives/ConfirmDialog'
import {
  employerAllowedTransitions,
  transitionRequiresConfirmation,
  type EmployerTransitionTarget,
} from '@/lib/applicationTransitions'
import type { Application } from '@/types/application'
import type { LocalizedText } from '@/i18n/messages'

interface ApplicationTransitionActionsProps {
  application: Application
  jobId: number | string
}

/**
 * Renders only the actions legal for the application's CURRENT status
 * (`applications/services.py:EMPLOYER_ALLOWED_TRANSITIONS`) — never a
 * disabled collection of illegal ones. Forward-progress actions
 * (Shortlist/Contact/Hire/Complete) submit directly; Reject/Cancel go
 * through a confirmation dialog first. A race where the Worker withdrew
 * (or the status otherwise changed) server-side surfaces as the
 * backend's own plain-language "Cannot transition..." message and
 * resyncs the cached list either way.
 */
export function ApplicationTransitionActions({ application, jobId }: ApplicationTransitionActionsProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [pendingTarget, setPendingTarget] = useState<'REJECTED' | 'CANCELLED' | null>(null)
  const [error, setError] = useState<LocalizedText | null>(null)

  const mutation = useMutation({
    mutationFn: (target: EmployerTransitionTarget) =>
      updateApplicationStatus(application.id, { status: target }),
    onSuccess: (updated) => {
      queryClient.setQueryData<Application[]>(jobApplicationsQueryKey(jobId), (current) =>
        current ? current.map((item) => (item.id === updated.id ? updated : item)) : current,
      )
      setPendingTarget(null)
      setError(null)
    },
    onError: (err: unknown) => {
      // The status may have changed server-side since this list loaded
      // (e.g. the Worker withdrew moments earlier) — resync rather than
      // trusting the stale local copy.
      void queryClient.invalidateQueries({ queryKey: jobApplicationsQueryKey(jobId) })
      setError({ text: (t) => failureMessage(err, t) })
    },
  })

  const targets = employerAllowedTransitions(application.status)

  if (targets.length === 0) return null

  const handleClick = (target: EmployerTransitionTarget) => {
    setError(null)
    if (transitionRequiresConfirmation(target)) {
      setPendingTarget(target)
    } else {
      mutation.mutate(target)
    }
  }

  // The closed dialog shows nothing, so either wording will do then.
  const dialogTarget = pendingTarget ?? 'REJECTED'

  return (
    <>
      <div className="flex flex-wrap gap-2">
        {targets.map((target) => (
          <Button
            key={target}
            variant={target === 'REJECTED' || target === 'CANCELLED' ? 'danger' : 'secondary'}
            onClick={() => handleClick(target)}
            isLoading={
              mutation.isPending &&
              mutation.variables === target &&
              !transitionRequiresConfirmation(target)
            }
          >
            {t(`applications.action.${target}`)}
          </Button>
        ))}
      </div>

      {error && pendingTarget === null && (
        <p role="alert" className="mt-2 text-sm font-medium text-danger-text">
          {error.text(t)}
        </p>
      )}

      <ConfirmDialog
        isOpen={pendingTarget !== null}
        title={t(`applications.confirm.${dialogTarget}.title`)}
        description={t(`applications.confirm.${dialogTarget}.body`, {
          name: application.worker_display_name || application.worker_username,
        })}
        confirmLabel={t(`applications.action.${dialogTarget}`)}
        cancelLabel={t('applications.confirm.back')}
        confirmVariant="danger"
        isConfirming={mutation.isPending}
        error={error?.text(t)}
        onConfirm={() => pendingTarget && mutation.mutate(pendingTarget)}
        onCancel={() => {
          setPendingTarget(null)
          setError(null)
        }}
      />
    </>
  )
}
