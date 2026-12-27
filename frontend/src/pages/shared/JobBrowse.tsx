import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import {
  browseJobs,
  browseJobsFromHome,
  browseJobsFromPlace,
  RoadDistancesOff,
  type JobBrowseFilters,
} from '@/api/endpoints/jobs'
import { ApiError, failureMessage } from '@/api/errors'
import { useAuthStore } from '@/state/authStore'
import type { PublicJobPost, RoadBrowse, WorkType } from '@/types/job'
import { PageContainer } from '@/components/primitives/PageContainer'
import { SkeletonCard } from '@/components/primitives/SkeletonCard'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { EmptyState } from '@/components/primitives/EmptyState'
import { Button } from '@/components/primitives/Button'
import { JobCard } from '@/components/shared/JobCard'
import { JobFilterPanel } from '@/components/shared/JobFilterPanel'
import { RoadDistance } from '@/components/shared/RoadDistance'
import { RoadGroups } from '@/components/shared/RoadGroups'
import { RoadSearchPanel, type RoadStart } from '@/components/shared/RoadSearchPanel'

const SKELETON_COUNT = 6
const GRID = 'grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3'

/** Results by road from a saved location must not outlive the session they belong to. */
export function JobBrowse() {
  const userId = useAuthStore((state) => state.user?.id)
  return <JobBrowsePage key={userId ?? 'visitor'} />
}

/**
 * Two lists that are never mixed: all jobs, the same for everybody and without distances,
 * or the result of one search by road distance. `category`/`subcategory`/`work_type` live
 * in the URL (so a Landing-page category tile or a shared link pre-filters this screen).
 * A place never does: it is only in the memory of this page.
 */
function JobBrowsePage() {
  const { t } = useTranslation()
  const [searchParams, setSearchParams] = useSearchParams()
  const [isRoadPanelOpen, setIsRoadPanelOpen] = useState(false)
  const role = useAuthStore((state) => state.user?.role)

  const categoryParam = searchParams.get('category')
  const subcategoryParam = searchParams.get('subcategory')
  const workTypeParam = searchParams.get('work_type')

  const categoryId = categoryParam ? Number(categoryParam) : null
  const subcategoryId = subcategoryParam ? Number(subcategoryParam) : null
  const workType = (workTypeParam as WorkType | null) ?? null

  const filters: JobBrowseFilters = {
    category: categoryId ?? undefined,
    subcategory: subcategoryId ?? undefined,
    workType: workType ?? undefined,
  }

  // A mutation, not a query: it is sent once per press, never again by itself, and
  // neither the place nor the answer is kept in a cache.
  const roadSearch = useMutation({
    mutationFn: (start: RoadStart) => {
      const { max_distance_km } = start
      if (start.from === 'home') return browseJobsFromHome(max_distance_km, filters)
      const { latitude, longitude, mode } = start
      return browseJobsFromPlace({ latitude, longitude, mode, max_distance_km }, filters)
    },
    gcTime: 0,
  })

  const jobsQuery = useQuery({
    queryKey: ['jobs', 'browse', filters],
    queryFn: () => browseJobs(filters),
    enabled: !roadSearch.isPending && !roadSearch.isSuccess,
  })

  // Every field that must change together (e.g. category + resetting
  // subcategory) has to go through ONE call with multiple keys — two
  // separate calls in the same tick would each read the same
  // pre-update `searchParams` snapshot, so the second call would
  // silently discard the first.
  const updateParams = (updates: Record<string, string | null>) => {
    const next = new URLSearchParams(searchParams)
    for (const [key, value] of Object.entries(updates)) {
      if (value === null) {
        next.delete(key)
      } else {
        next.set(key, value)
      }
    }
    // Other filters need another search, and only a press may send one.
    roadSearch.reset()
    setSearchParams(next, { replace: true })
  }

  const handleCloseRoadPanel = () => {
    setIsRoadPanelOpen(false)
    // Gives up a search that is still running: its answer is ignored when it comes.
    // A finished result stays until the person asks for all jobs.
    if (roadSearch.isPending) roadSearch.reset()
  }

  const hasActiveFilters = Boolean(categoryId || subcategoryId || workType)

  const handleClearFilters = () => {
    roadSearch.reset()
    setSearchParams({}, { replace: true })
  }

  return (
    <PageContainer>
      <h1 className="mb-6 text-2xl font-semibold text-text-primary">{t('jobs.browse.title')}</h1>

      <div className="mb-4">
        <JobFilterPanel
          categoryId={categoryId}
          subcategoryId={subcategoryId}
          workType={workType}
          onCategoryChange={(id) =>
            // Changing category always resets subcategory too — both are
            // applied in a single updateParams call so neither update
            // clobbers the other (see updateParams's own note on this).
            updateParams({ category: id ? String(id) : null, subcategory: null })
          }
          onSubcategoryChange={(id) => updateParams({ subcategory: id ? String(id) : null })}
          onWorkTypeChange={(wt) => updateParams({ work_type: wt })}
          onClearFilters={handleClearFilters}
          hasActiveFilters={hasActiveFilters}
        />
      </div>

      {/* The API refuses employers. */}
      {role !== 'EMPLOYER' && (
        <div className="mb-6">
          {isRoadPanelOpen ? (
            <section className="rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card">
              <div className="mb-4 flex items-start justify-between gap-3">
                <h2 className="text-lg font-semibold text-text-primary">{t('commute.browse.title')}</h2>
                <Button variant="secondary" onClick={handleCloseRoadPanel}>
                  {t('commute.browse.close')}
                </Button>
              </div>
              <RoadSearchPanel
                canUseHome={role === 'WORKER'}
                isSearching={roadSearch.isPending}
                onSearch={(start) => roadSearch.mutate(start)}
              />
            </section>
          ) : (
            <Button variant="secondary" onClick={() => setIsRoadPanelOpen(true)}>
              {t('commute.browse.open')}
            </Button>
          )}
        </div>
      )}

      {roadSearch.isPending && (
        <div>
          <p role="status" className="mb-4 text-base text-text-secondary">
            {t('commute.working')}
          </p>
          <Skeletons />
        </div>
      )}

      {roadSearch.isSuccess && (
        <RoadResults answer={roadSearch.data} start={roadSearch.variables} onShowAll={() => roadSearch.reset()} />
      )}

      {!roadSearch.isPending && !roadSearch.isSuccess && (
        <section>
          {roadSearch.isError && <RoadFailure error={roadSearch.error} />}
          <h2 className="text-lg font-semibold text-text-primary">{t('commute.browse.allJobs')}</h2>
          <p className="mb-4 text-sm text-text-secondary">{t('commute.browse.allJobsHint')}</p>

          {jobsQuery.isLoading && <Skeletons />}

          {jobsQuery.isError && (
            <ErrorBanner message={failureMessage(jobsQuery.error, t)} onRetry={() => jobsQuery.refetch()} />
          )}

          {jobsQuery.isSuccess && jobsQuery.data.length === 0 && (
            <EmptyState
              title={t('jobs.browse.emptyTitle')}
              description={t('jobs.browse.emptyBody')}
              action={
                hasActiveFilters ? (
                  <Button variant="secondary" onClick={handleClearFilters}>
                    {t('jobs.browse.clearFilters')}
                  </Button>
                ) : undefined
              }
            />
          )}

          {jobsQuery.isSuccess && jobsQuery.data.length > 0 && (
            <div className={GRID}>
              {jobsQuery.data.map((job: PublicJobPost) => (
                <JobCard key={job.id} job={job} />
              ))}
            </div>
          )}
        </section>
      )}
    </PageContainer>
  )
}

function Skeletons() {
  return (
    <div className={GRID}>
      {Array.from({ length: SKELETON_COUNT }).map((_, index) => (
        <SkeletonCard key={index} />
      ))}
    </div>
  )
}

/** Road distances failed or are off. All jobs follow, and must not look like the result. */
function RoadFailure({ error }: { error: Error }) {
  const { t } = useTranslation()
  let message = failureMessage(error, t)
  if (error instanceof RoadDistancesOff) message = t('server.road_browse_off')
  else if (error instanceof ApiError && error.kind === 'server' && !error.detail) message = t('commute.browse.failed')
  return (
    <div role="alert" className="mb-6 rounded-md bg-warning-bg px-4 py-3 text-sm text-warning-text">
      <p className="font-semibold">{message}</p>
      <p>{t('commute.browse.fallback')}</p>
    </div>
  )
}

interface RoadResultsProps {
  answer: RoadBrowse
  /** What was searched for. The form can have changed since. */
  start: RoadStart
  onShowAll: () => void
}

function RoadResults({ answer, start, onShowAll }: RoadResultsProps) {
  const { t } = useTranslation()
  const isHome = start.from === 'home'
  const km = start.max_distance_km
  const isEmpty = answer.verified.length === 0 && answer.not_verified.length === 0

  return (
    <section>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div role="status">
          <h2 className="text-lg font-semibold text-text-primary">
            {t(isHome ? 'commute.browse.resultsHome' : 'commute.browse.resultsPlace')}
          </h2>
          <p className="text-sm text-text-secondary">
            {isHome
              ? t('commute.browse.resultsWithinHome', { km })
              : t('commute.browse.resultsWithin', { km, mode: t(`commute.mode.${start.mode}`) })}
          </p>
        </div>
        <Button variant="secondary" onClick={onShowAll}>
          {t('commute.browse.showAll')}
        </Button>
      </div>

      <RoadGroups
        answer={answer}
        className={GRID}
        headingLevel="h3"
        usesProfile={isHome}
        renderRow={({ job, commute }, _index, { hideReason }) => (
          <JobCard key={job.id} job={job} travel={<RoadDistance commute={commute} hideReason={hideReason} />} />
        )}
      />

      {isEmpty && (
        <div className="mt-6">
          <EmptyState
            title={
              // Without a complete search, nobody knows that there are none.
              answer.ranking === 'complete' ? t('commute.browse.noneInRange') : t('jobs.browse.emptyTitle')
            }
            description={t('commute.browse.noneInRangeHint')}
          />
        </div>
      )}
    </section>
  )
}
