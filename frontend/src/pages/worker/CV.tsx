import { useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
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
import { toLanguage, type Language } from '@/i18n/language'
import type { LocalizedText } from '@/i18n/messages'

/**
 * `GET /api/profiles/worker/me/cv/preview/` (HTML) and
 * `GET /api/profiles/worker/me/cv/pdf/` (binary PDF) — both fully derived
 * from the worker's own stored profile data
 * (profiles/services.py:render_worker_cv_html/render_worker_cv_pdf). No
 * manual CV editor exists; editing happens on the Profile screen.
 *
 * The CV starts in the language of the page. A choice made here is only for
 * the CV: it never changes the page, and the page no longer changes it.
 */
export function WorkerCV() {
  const { t, i18n } = useTranslation()
  const [chosenLanguage, setChosenLanguage] = useState<Language | null>(null)
  const cvLanguage = chosenLanguage ?? toLanguage(i18n.language)
  const profileQuery = useWorkerProfile()
  const previewQuery = useQuery({
    queryKey: ['profiles', 'worker', 'me', 'cv', 'preview', cvLanguage],
    queryFn: () => fetchWorkerCvPreviewHtml(cvLanguage),
    // Keeps a photo that is chosen but not uploaded while the language changes.
    placeholderData: keepPreviousData,
  })

  const [isDownloading, setIsDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState<LocalizedText | null>(null)

  async function handleDownload() {
    setDownloadError(null)
    setIsDownloading(true)

    try {
      const { blob, filename } = await fetchWorkerCvPdf(cvLanguage)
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

  function chooseLanguage(language: Language) {
    setChosenLanguage(language)
    setDownloadError(null)
  }

  const hasNoProfile = previewQuery.error instanceof ApiError && previewQuery.error.status === 404

  return (
    <PageContainer>
      <h1 className="text-2xl font-semibold text-text-primary">{t('cv.title')}</h1>
      <p className="mt-1 text-base text-text-secondary">
        <Trans
          i18nKey="cv.intro"
          components={{ page: <Link to="/worker/profile" className="font-semibold text-brand-primary hover:underline" /> }}
        />
      </p>

      {/* Outside the states below, so that a language that fails can be changed back. */}
      {!hasNoProfile && (
        <CVLanguageChoice value={cvLanguage} onChange={chooseLanguage} disabled={isDownloading} />
      )}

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

            {previewQuery.isPlaceholderData ? (
              <SkeletonBlock className="h-[70vh] w-full" />
            ) : (
              <CVPreviewFrame html={previewQuery.data} />
            )}
          </>
        )}
      </div>
    </PageContainer>
  )
}

/** Each language is named in itself, as in the language switch of the page. */
const CV_LANGUAGES: { language: Language; name: string }[] = [
  { language: 'ne', name: 'नेपाली' },
  { language: 'en', name: 'English' },
]

interface CVLanguageChoiceProps {
  value: Language
  onChange: (language: Language) => void
  disabled: boolean
}

function CVLanguageChoice({ value, onChange, disabled }: CVLanguageChoiceProps) {
  const { t } = useTranslation()

  return (
    <fieldset className="mt-6" disabled={disabled} aria-describedby="cv-language-hint">
      <legend className="text-base font-semibold text-text-primary">{t('cv.language')}</legend>
      <div className="flex flex-wrap gap-x-6">
        {CV_LANGUAGES.map(({ language, name }) => (
          <label
            key={language}
            className="flex min-h-touch cursor-pointer items-center gap-2 text-base text-text-primary"
          >
            <input
              type="radio"
              name="cv-language"
              value={language}
              checked={value === language}
              onChange={() => onChange(language)}
              className="h-5 w-5 accent-brand-primary"
            />
            <span lang={language}>{name}</span>
          </label>
        ))}
      </div>
      <p id="cv-language-hint" className="text-sm text-text-secondary">
        {t('cv.languageHint')}
      </p>
    </fieldset>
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
