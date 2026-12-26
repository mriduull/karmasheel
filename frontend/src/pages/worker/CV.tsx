import { useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { fetchWorkerCvPdf, fetchWorkerCvPreviewHtml } from '@/api/endpoints/profiles'
import { ApiError, failureMessage } from '@/api/errors'
import { useWorkerProfile } from '@/hooks/useWorkerProfile'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonBlock } from '@/components/primitives/SkeletonBlock'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { EmptyState } from '@/components/primitives/EmptyState'
import { Button } from '@/components/primitives/Button'
import { CVPreviewFrame } from '@/components/shared/CVPreviewFrame'
import { ProfilePhotoUpload } from '@/components/shared/ProfilePhotoUpload'
import type { LocalizedText } from '@/i18n/messages'

/**
 * `GET /api/profiles/worker/me/cv/preview/` (HTML) and
 * `GET /api/profiles/worker/me/cv/pdf/` (binary PDF) — both fully derived
 * from the worker's own stored profile data
 * (profiles/services.py:render_worker_cv_html/render_worker_cv_pdf). No
 * manual CV editor exists; editing happens on the Profile screen.
 */
export function WorkerCV() {
  const { t } = useTranslation()
  const profileQuery = useWorkerProfile()
  const previewQuery = useQuery({
    queryKey: ['profiles', 'worker', 'me', 'cv', 'preview'],
    queryFn: fetchWorkerCvPreviewHtml,
  })

  const [isDownloading, setIsDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState<LocalizedText | null>(null)

  async function handleDownload() {
    setDownloadError(null)
    setIsDownloading(true)

    try {
      const { blob, filename } = await fetchWorkerCvPdf()
      const objectUrl = URL.createObjectURL(blob)

      const link = document.createElement('a')
      link.href = objectUrl
      link.download = filename
      document.body.appendChild(link)
      link.click()
      link.remove()

      // Revoke once the browser has had a chance to start the download —
      // never left dangling, and never revoked before `click()` runs.
      URL.revokeObjectURL(objectUrl)
    } catch (error) {
      setDownloadError({ text: (t) => failureMessage(error, t) })
    } finally {
      setIsDownloading(false)
    }
  }

  return (
    <PageContainer>
      <h1 className="text-2xl font-semibold text-text-primary">{t('cv.title')}</h1>
      <p className="mt-1 text-base text-text-secondary">
        <Trans
          i18nKey="cv.intro"
          components={{ page: <Link to="/worker/profile" className="font-semibold text-brand-primary hover:underline" /> }}
        />
      </p>

      <div className="mt-6">
        {previewQuery.isLoading && (
          <div className="flex flex-col gap-4">
            <SkeletonBlock className="h-8 w-1/2" />
            <SkeletonBlock className="h-[60vh] w-full" />
          </div>
        )}

        {previewQuery.isError && (
          <PreviewError error={previewQuery.error} onRetry={() => previewQuery.refetch()} />
        )}

        {previewQuery.isSuccess && (
          <>
            <section className="mb-4 rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card sm:p-6">
              <h2 className="text-lg font-semibold text-text-primary">{t('profile.photo.title')}</h2>
              <p className="mt-1 text-sm text-text-secondary">{t('profile.photo.cvHint')}</p>
              <div className="mt-4">
                <ProfilePhotoUpload
                  currentPhotoUrl={profileQuery.data?.profile_photo_url ?? null}
                  onUploaded={() => previewQuery.refetch()}
                />
              </div>
            </section>

            <div className="mb-4">
              <Button variant="primary" onClick={handleDownload} isLoading={isDownloading}>
                <Download size={18} aria-hidden="true" />
                {t('cv.download')}
              </Button>
              {downloadError && (
                <p role="alert" className="mt-2 text-sm font-medium text-danger-text">
                  {downloadError.text(t)}
                </p>
              )}
            </div>

            <CVPreviewFrame html={previewQuery.data} />
          </>
        )}
      </div>
    </PageContainer>
  )
}

function PreviewError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const { t } = useTranslation()
  if (error instanceof ApiError && error.status === 404) {
    return (
      <EmptyState
        title={t('cv.noProfileTitle')}
        description={t('cv.noProfileBody')}
        action={
          <Link to="/worker/profile">
            <Button variant="primary">{t('cv.completeProfile')}</Button>
          </Link>
        }
      />
    )
  }

  return (
    <ErrorBanner
      message={failureMessage(error, t)}
      onRetry={onRetry}
    />
  )
}
