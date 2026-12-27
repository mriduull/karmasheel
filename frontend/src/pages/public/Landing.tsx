import { useState, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { textLanguage } from '@/i18n/language'
import { categoryName, subcategoryName, taxonomyName } from '@/i18n/taxonomy'
import { CheckCircle2, Clock, MapPin, Search, UserPlus } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { fetchTaxonomyTree } from '@/api/endpoints/taxonomy'
import { browseJobs } from '@/api/endpoints/jobs'
import type { RoadJobRecommendation } from '@/types/recommendation'
import type { WorkType } from '@/types/job'
import { Button } from '@/components/primitives/Button'
import { SkeletonCard } from '@/components/primitives/SkeletonCard'
import { CategorySelect } from '@/components/shared/CategorySelect'
import { WorkTypeSelect } from '@/components/shared/WorkTypeSelect'
import { JobRecommendationCard } from '@/components/shared/JobRecommendationCard'
import { Footer } from '@/components/layout/Footer'
import { MatchlineHero } from '@/components/landing/MatchlineHero'
import { LandingCategoryCard, ExploreAllCategoriesCard } from '@/components/landing/LandingCategoryCard'
import { LandingJobCard } from '@/components/landing/LandingJobCard'
import { ProcessStepCard } from '@/components/landing/ProcessStepCard'

const HOW_IT_WORKS_STEPS = [
  { id: 'profile', icon: UserPlus, linkTo: '/register' },
  { id: 'matched', icon: Search, linkTo: '/jobs' },
  { id: 'work', icon: CheckCircle2, linkTo: '/register' },
] as const

const WORKER_VALUE_POINTS = ['free', 'explained', 'track'] as const
const EMPLOYER_VALUE_POINTS = ['reach', 'compare', 'track'] as const

const CATEGORY_TEASER_LIMIT = 6
const JOB_PREVIEW_LIMIT = 6

const SECTION_WRAP = 'mx-auto max-w-6xl px-4 sm:px-6 lg:px-8'

/**
 * Fixed, illustrative example — not a live recommendation. Reused verbatim
 * with `JobRecommendationCard` (same component the authenticated worker
 * recommendation pages use) so the demonstrated explanation is
 * the real UI, only the data is fixed. Never fetched from
 * `/api/recommendations/*` — those endpoints require an authenticated
 * Worker/Employer and have no public/anonymous variant.
 */
const EXAMPLE_MISSING_SKILL = {
  id: 105,
  name: 'Panel Fault Diagnosis',
  name_ne: 'बिजुलीको प्यानलको खराबी पत्ता लगाउने',
  subcategory: 'Electrical',
}

const EXAMPLE_ROAD_KM = 2.4

const exampleJobRecommendation = (t: TFunction): RoadJobRecommendation => ({
  commute: {
    state: 'verified',
    mode: 'motorcycle',
    confidence: 'normal',
    radius: 'inside',
    distance_km: EXAMPLE_ROAD_KM,
    duration_minutes: 8,
  },
  score_basis: 'with_commute',
  final_score: 92,
  score_without_commute: 92,
  score_range: [92, 92],
  skill: {
    skill_score: 92,
    required_skill_coverage: 80,
    cosine_similarity_score: 88,
    matched_required_skills: [
      { id: 101, name: 'House Wiring', name_ne: 'घरमा बिजुलीको तार जडान', subcategory: 'Electrical' },
      { id: 102, name: 'Circuit Breaker Installation', name_ne: 'सर्किट ब्रेकर जडान', subcategory: 'Electrical' },
      { id: 103, name: 'Electrical Safety', name_ne: 'बिजुलीको काममा सुरक्षा', subcategory: 'Electrical' },
      { id: 104, name: 'Conduit Fitting', name_ne: 'तार राख्ने पाइप जडान', subcategory: 'Electrical' },
    ],
    missing_required_skills: [EXAMPLE_MISSING_SKILL],
    matched_preferred_skills: [],
  },
  distance_score: 88,
  experience_score: 95,
  availability_preference_score: 90,
  wage_compatibility_score: 90,
  travel_radius_compatibility_score: 90,
  reliability_verification_score: 96,
  reliability_sub_scores: {
    contact_verified: true,
    profile_completeness: 100,
    verification_status: 'VERIFIED',
  },
  employer_side_suitability: 90,
  worker_side_suitability: 92,
  reciprocal_preference_score: 88,
  reasons: [
    t('landing.explained.reasonSkills', { matched: 4, total: 5 }),
    t('landing.explained.reasonAvailable'),
    t('landing.explained.reasonExperience', { years: 4 }),
  ],
  warnings: [t('landing.explained.warningSkill', { skill: taxonomyName(t, EXAMPLE_MISSING_SKILL) })],
  job: {
    id: 0,
    title: t('landing.explained.jobTitle'),
    category_name: 'Construction & Repair',
    category_name_ne: 'निर्माण र मर्मत',
    subcategory_name: 'Electrical',
    subcategory_name_ne: 'बिजुलीको काम',
    employer_name: 'Kathmandu Home Services Pvt. Ltd.',
    address: 'Baneshwor, Kathmandu',
    required_experience_years: 3,
    wage_type: 'DAILY',
    wage_amount: '1800.00',
    work_type: 'CONTRACT',
    status: 'ACTIVE',
  },
})

/** Alternating pale/white section background band, matching the
 * reference's section rhythm — content width/padding stay on the same
 * `SECTION_WRAP` container used throughout. */
function Section({ tone = 'base', children }: { tone?: 'base' | 'muted'; children: ReactNode }) {
  return (
    <section className={tone === 'muted' ? 'bg-surface-muted' : undefined}>
      <div className={`${SECTION_WRAP} py-12 lg:py-16`}>{children}</div>
    </section>
  )
}

/** One small floating stat pill over the hero image — always rendered
 * inside the "Example match" labeled group below, never standalone, so it
 * can never be mistaken for a live personalized statistic. */
function HeroExampleChip({ icon: Icon, label }: { icon: LucideIcon; label: string }) {
  return (
    <span className="flex items-center gap-1.5 rounded-full bg-surface px-3 py-1.5 text-xs font-semibold text-text-primary shadow-float">
      <Icon size={14} className="shrink-0 text-brand-secondary" aria-hidden="true" />
      {label}
    </span>
  )
}

export function Landing() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [heroCategory, setHeroCategory] = useState<number | null>(null)
  const [heroWorkType, setHeroWorkType] = useState<WorkType | null>(null)

  const categoriesQuery = useQuery({
    queryKey: ['taxonomy', 'tree'],
    queryFn: fetchTaxonomyTree,
  })

  const jobsPreviewQuery = useQuery({
    queryKey: ['jobs', 'browse', 'landing-preview'],
    queryFn: () => browseJobs(),
  })

  const exampleMatch = exampleJobRecommendation(t)
  const categories = categoriesQuery.data?.slice(0, CATEGORY_TEASER_LIMIT) ?? []
  const previewJobs = jobsPreviewQuery.data?.slice(0, JOB_PREVIEW_LIMIT) ?? []

  const handleHeroSearch = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const params = new URLSearchParams()
    if (heroCategory !== null) params.set('category', String(heroCategory))
    if (heroWorkType !== null) params.set('work_type', heroWorkType)
    navigate(params.toString() ? `/jobs?${params.toString()}` : '/jobs')
  }

  return (
    <div>
      {/* Hero */}
      <Section>
        <div className="grid grid-cols-1 gap-10 lg:grid-cols-2 lg:items-center">
          <div className="flex flex-col items-start gap-6 text-left">
            <h1 className="font-display text-3xl font-semibold text-text-primary lg:text-4xl">
              {t('landing.hero.title')}
            </h1>
            <p className="max-w-xl text-lg text-text-secondary">
              {t('landing.hero.body', { brand: t('brand.name') })}
            </p>

            <form
              onSubmit={handleHeroSearch}
              className="grid w-full grid-cols-1 gap-3 rounded-md border border-text-secondary/10 bg-surface p-3 shadow-card sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-end"
            >
              <CategorySelect value={heroCategory} onChange={setHeroCategory} />
              <WorkTypeSelect value={heroWorkType} onChange={setHeroWorkType} />
              <Button type="submit" variant="primary" className="w-full sm:w-auto">
                <Search size={18} aria-hidden="true" />
                {t('landing.hero.search')}
              </Button>
            </form>

            <div className="flex w-full flex-col gap-3 sm:w-auto sm:flex-row">
              <Link to="/register?role=WORKER" className="w-full sm:w-auto">
                <Button variant="primary" className="w-full sm:w-auto">
                  {t('landing.lookingForWork')}
                </Button>
              </Link>
              <Link to="/register?role=EMPLOYER" className="w-full sm:w-auto">
                <Button variant="secondary" className="w-full sm:w-auto">
                  {t('landing.needWorkers')}
                </Button>
              </Link>
            </div>
          </div>

          <div className="relative flex h-80 items-end justify-center overflow-visible lg:h-[420px]">
            <img
              src="/images/landing/electrician-hero.png"
              alt={t('landing.hero.imageAlt')}
              className="max-h-full w-auto max-w-full object-contain"
            />
            <div
              role="group"
              aria-label={t('landing.hero.exampleLabel')}
              className="absolute bottom-4 left-0 flex flex-col items-start gap-2 sm:left-4"
            >
              <span className="rounded-full bg-warning-bg px-3 py-1 text-xs font-semibold text-warning-text">
                {t('landing.example')}
              </span>
              <HeroExampleChip icon={CheckCircle2} label={t('landing.hero.exampleSkills', { matched: 4, total: 5 })} />
              <HeroExampleChip icon={MapPin} label={t('commute.byRoad', { distance: EXAMPLE_ROAD_KM })} />
              <HeroExampleChip icon={Clock} label={t('landing.hero.exampleAvailable')} />
            </div>
          </div>
        </div>
      </Section>

      {/* Human & Local moment */}
      <Section tone="muted">
        <div className="grid grid-cols-1 gap-8 lg:grid-cols-2 lg:items-center">
          <img
            src="/images/landing/cook-real-work.png"
            alt={t('landing.people.imageAlt')}
            className="h-64 w-full rounded-md object-cover lg:h-80"
          />
          <div className="flex flex-col gap-3">
            <h2 className="font-display text-2xl font-semibold text-text-primary">
              {t('landing.people.title')}
            </h2>
            <p className="text-base text-text-secondary">
              {t('landing.people.body')}
            </p>
            <div className="mt-1 flex flex-wrap gap-2">
              {(['electrical', 'driving', 'cleaning'] as const).map((trade) => (
                <span
                  key={trade}
                  className="rounded-full bg-surface px-3 py-1 text-sm font-medium text-text-primary"
                >
                  {t(`landing.people.${trade}`)}
                </span>
              ))}
            </div>
            <div className="mt-2 flex flex-wrap gap-3">
              <Link to="/jobs">
                <Button variant="primary">{t('landing.people.exploreJobs')}</Button>
              </Link>
              <a href="#how-it-works">
                <Button variant="secondary">{t('landing.howItWorks.title')}</Button>
              </a>
            </div>
          </div>
        </div>
      </Section>

      {/* Category teaser — hidden entirely if empty or unavailable,
          rather than showing a broken empty box (design spec §4). */}
      {categoriesQuery.isLoading && (
        <Section>
          <h2 className="mb-6 text-2xl font-semibold text-text-primary">{t('landing.categories.title')}</h2>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
            {Array.from({ length: CATEGORY_TEASER_LIMIT }).map((_, index) => (
              <SkeletonCard key={index} />
            ))}
          </div>
        </Section>
      )}
      {categories.length > 0 && (
        <Section>
          <h2 className="mb-2 text-2xl font-semibold text-text-primary">{t('landing.categories.title')}</h2>
          <p className="mb-6 text-base text-text-secondary">
            {t('landing.categories.body')}
          </p>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
            {categories.map((category) => (
              <LandingCategoryCard key={category.id} category={category} />
            ))}
            <ExploreAllCategoriesCard />
          </div>
        </Section>
      )}

      {/* How it works */}
      <Section tone="muted">
        <h2 id="how-it-works" className="mb-8 text-center font-display text-2xl font-semibold text-text-primary">
          {t('landing.howItWorks.title')}
        </h2>
        <div className="flex flex-col gap-6 sm:flex-row">
          {HOW_IT_WORKS_STEPS.map((step, index) => (
            <ProcessStepCard
              key={step.id}
              step={index + 1}
              icon={step.icon}
              title={t(`landing.howItWorks.${step.id}.title`)}
              body={t(`landing.howItWorks.${step.id}.body`)}
              linkTo={step.linkTo}
              linkLabel={t(`landing.howItWorks.${step.id}.link`)}
            />
          ))}
        </div>
      </Section>

      {/* Active-job preview — same "hide gracefully if empty" rule. */}
      {previewJobs.length > 0 && (
        <Section>
          <div className="mb-6 flex flex-wrap items-baseline justify-between gap-3">
            <div>
              <h2 className="text-2xl font-semibold text-text-primary">{t('landing.recentJobs.title')}</h2>
              <p className="mt-1 text-base text-text-secondary">{t('landing.recentJobs.body')}</p>
            </div>
            <Link to="/jobs" className="text-sm font-semibold text-brand-primary hover:underline">
              {t('landing.recentJobs.showAll')}
            </Link>
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {previewJobs.map((job) => (
              <LandingJobCard key={job.id} job={job} />
            ))}
          </div>
        </Section>
      )}

      {/* Matchline promo — relocated interactive example, recomposed as a
          clean image+text promotional section (Karmasheel Design
          Constitution §10, §41). */}
      <Section tone="muted">
        <MatchlineHero />
      </Section>

      {/* Explained match example — the real RecommendationCard, fed one
          fixed example so the demonstrated explanation is genuine UI. */}
      <Section>
        <div className="mb-6 flex flex-wrap items-baseline gap-3">
          <h2 className="text-2xl font-semibold text-text-primary">{t('landing.explained.title')}</h2>
          <span className="rounded-full bg-warning-bg px-3 py-1 text-xs font-semibold text-warning-text">
            {t('landing.example')}
          </span>
        </div>
        <p className="mb-4 text-sm text-text-secondary">
          {t('landing.explained.note')}
        </p>
        <div className="max-w-2xl">
          <JobRecommendationCard
            rank={1}
            recommendation={exampleMatch}
            header={
              <div>
                <p className="text-lg font-semibold text-text-primary">
                  {exampleMatch.job.title}
                </p>
                <p className="text-sm text-text-secondary" lang={textLanguage(categoryName(t, exampleMatch.job))}>
                  {exampleMatch.job.employer_name} &middot;{' '}
                  {categoryName(t, exampleMatch.job)} /{' '}
                  {subcategoryName(t, exampleMatch.job)}
                </p>
                <p className="text-sm text-text-secondary" lang="en">{exampleMatch.job.address}</p>
              </div>
            }
          />
        </div>
      </Section>

      {/* Why workers/employers trust Karmasheel — replaces fabricated
          testimonials with labeled, real value points (no invented people
          or quotes). */}
      <Section tone="muted">
        <div className="grid grid-cols-1 gap-8 sm:grid-cols-2">
          <div className="flex flex-col gap-3 rounded-md border border-text-secondary/10 bg-surface p-6 shadow-card">
            <h2 className="text-xl font-semibold text-text-primary">{t('landing.workerValue.title')}</h2>
            <ul className="flex flex-col gap-2">
              {WORKER_VALUE_POINTS.map((point) => (
                <li key={point} className="flex items-start gap-2 text-base text-text-secondary">
                  <CheckCircle2 size={18} className="mt-0.5 shrink-0 text-brand-secondary" aria-hidden="true" />
                  {t(`landing.workerValue.${point}`)}
                </li>
              ))}
            </ul>
          </div>
          <div className="flex flex-col gap-3 rounded-md border border-text-secondary/10 bg-surface p-6 shadow-card">
            <h2 className="text-xl font-semibold text-text-primary">{t('landing.employerValue.title')}</h2>
            <ul className="flex flex-col gap-2">
              {EMPLOYER_VALUE_POINTS.map((point) => (
                <li key={point} className="flex items-start gap-2 text-base text-text-secondary">
                  <CheckCircle2 size={18} className="mt-0.5 shrink-0 text-brand-primary" aria-hidden="true" />
                  {t(`landing.employerValue.${point}`)}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </Section>

      {/* Final CTA — a light warm surface, not a dark block, so it reuses
          Button's existing primary/secondary variants unmodified. */}
      <Section>
        <div className="flex flex-col items-center gap-4 rounded-lg bg-surface-muted px-6 py-12 text-center">
          <h2 className="font-display text-2xl font-semibold text-text-primary">
            {t('landing.cta')}
          </h2>
          <div className="flex flex-col items-center justify-center gap-3 sm:flex-row">
            <Link to="/register?role=WORKER">
              <Button variant="primary">{t('landing.lookingForWork')}</Button>
            </Link>
            <Link to="/register?role=EMPLOYER">
              <Button variant="secondary">{t('landing.needWorkers')}</Button>
            </Link>
          </div>
        </div>
      </Section>

      <Footer />
    </div>
  )
}
