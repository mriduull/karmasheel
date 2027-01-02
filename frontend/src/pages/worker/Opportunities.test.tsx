import i18next from '@/i18n'
import { beforeEach, describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { renderWithProviders, resetAuthStore, setAuthenticatedUser } from '@/test/utils'
import {
  buildJobRecommendationFixture,
  buildMissingSkillAdvisoryFixture,
  buildOpportunityAdvisoryFixture,
} from '@/test/fixtures'
import { WorkerOpportunities } from './Opportunities'

const WORKER_USER = {
  id: 1,
  username: 'demo_worker_hari',
  email: 'hari@example.com',
  phone_number: '9811100013',
  role: 'WORKER' as const,
  is_contact_verified: false,
}

/** Every way a reference can be broken, beside one that is whole. */
const BROKEN = {
  reasons: ['Located 2.1 km from the job.', 'Matches 1 of 2 required skills.', 'Added later.', 'Available for work.'],
  reason_codes: [
    { code: 'match_distance' },
    { code: 'match_required_skills', params: { matched: 1 } },
    { code: 'added_later', params: {} },
    { code: 'match_worker_available', params: {} },
  ],
  warnings: ['Missing required skill(s): Tile Installation.', 'Missing required skill(s): Grouting.'],
  warning_codes: [
    { code: 'match_missing_required_skills', params: { skills: [{ id: 6 }] } },
    { code: 'match_missing_required_skills', params: { skills: 'Grouting' } },
  ],
}

describe('WorkerOpportunities', () => {
  beforeEach(() => {
    resetAuthStore()
    setAuthenticatedUser(WORKER_USER)
  })

  it('renders near-miss jobs with their scores', async () => {
    server.use(
      // No overlapping missing-skill job_ids here — this test is only
      // about the near-miss section, kept free of the (legitimate)
      // duplicate-link case covered by the missing-skills test below.
      http.get(`${API_ROOT}/recommendations/opportunities/`, () =>
        HttpResponse.json(buildOpportunityAdvisoryFixture({ missing_skills: [] })),
      ),
    )

    renderWithProviders(<WorkerOpportunities />)

    expect(await screen.findByText('Bathroom & Tile Renovation')).toBeInTheDocument()
    expect(screen.getByText('67')).toBeInTheDocument()
  })

  it('renders ranked missing-skill suggestions as plain sentences with job links', async () => {
    server.use(
      http.get(`${API_ROOT}/recommendations/opportunities/`, () =>
        HttpResponse.json(
          buildOpportunityAdvisoryFixture({
            missing_skills: [
              buildMissingSkillAdvisoryFixture({
                skill: { id: 6, name: 'Tile Installation', subcategory: 'Masonry' },
                missing_frequency: 2,
                job_ids: [7, 13],
              }),
            ],
            near_miss_jobs: [
              buildJobRecommendationFixture({ job: { id: 7, title: 'Bathroom & Tile Renovation' } }),
              buildJobRecommendationFixture({ job: { id: 13, title: 'Floor Tiling and Masonry Repair' } }),
            ],
          }),
        ),
      ),
    )

    renderWithProviders(<WorkerOpportunities />)

    expect(await screen.findByText(/tile installation/i)).toBeInTheDocument()
    expect(screen.getByText(/a required skill for 2 jobs that came close in our match estimate/i)).toBeInTheDocument()
    expect(screen.getAllByText(/^Match scores are estimates/)).toHaveLength(1)

    // Scoped to the "Skills that would help" section specifically — the
    // same job legitimately also appears as its own near-miss card above,
    // with its own separate link of the same accessible name.
    const skillsSection = screen.getByRole('heading', { name: 'Skills that would help' })
      .closest('section') as HTMLElement
    expect(within(skillsSection).getByRole('link', { name: 'Bathroom & Tile Renovation' })).toHaveAttribute(
      'href',
      '/jobs/7',
    )
    expect(
      within(skillsSection).getByRole('link', { name: 'Floor Tiling and Masonry Repair' }),
    ).toHaveAttribute('href', '/jobs/13')
  })

  it('shows a positive-framed empty state when there is nothing to advise on', async () => {
    server.use(
      http.get(`${API_ROOT}/recommendations/opportunities/`, () =>
        HttpResponse.json({ near_miss_jobs: [], missing_skills: [] }),
      ),
    )

    renderWithProviders(<WorkerOpportunities />)

    expect(
      await screen.findByText('No near-miss jobs to show right now'),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View Recommended Jobs' })).toHaveAttribute(
      'href',
      '/worker/recommendations',
    )
  })

  it('surfaces the missing-location warning inside a near-miss card, matching the seeded Gita scenario', async () => {
    server.use(
      http.get(`${API_ROOT}/recommendations/opportunities/`, () =>
        HttpResponse.json(
          buildOpportunityAdvisoryFixture({
            near_miss_jobs: [
              buildJobRecommendationFixture({
                distance_km: null,
                distance_score: null,
                warnings: ['Worker location is unavailable; distance could not be calculated.'],
                job: { id: 8, title: 'Home Cooking for Family Event' },
              }),
            ],
            missing_skills: [
              buildMissingSkillAdvisoryFixture({ skill: { id: 9, name: 'Kitchen Helper', subcategory: 'Cooking' }, job_ids: [8] }),
            ],
          }),
        ),
      ),
    )

    renderWithProviders(<WorkerOpportunities />)

    expect(await screen.findByText('Distance unknown')).toBeInTheDocument()
  })

  it('shows a retryable error state on API failure', async () => {
    server.use(
      http.get(`${API_ROOT}/recommendations/opportunities/`, () =>
        HttpResponse.json({ detail: 'Server error' }, { status: 500 }),
      ),
    )

    renderWithProviders(<WorkerOpportunities />)

    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })

  it('has no automatically-detectable accessibility violations', async () => {
    server.use(
      http.get(`${API_ROOT}/recommendations/opportunities/`, () =>
        HttpResponse.json(buildOpportunityAdvisoryFixture()),
      ),
    )

    const { container } = renderWithProviders(<WorkerOpportunities />)
    await waitFor(() => {
      expect(screen.getAllByText('Bathroom & Tile Renovation').length).toBeGreaterThan(0)
    })

    const results = await axe(container)
    expect(results).toHaveNoViolations()
  })

  it('shows the original English for match explanations with broken codes', async () => {
    let requests = 0
    server.use(
      http.get(`${API_ROOT}/recommendations/opportunities/`, () => {
        requests += 1
        return HttpResponse.json({
          near_miss_jobs: [{ ...buildJobRecommendationFixture(), ...BROKEN }],
          missing_skills: [
            {
              ...buildMissingSkillAdvisoryFixture({ skill: { id: 6, name: 'Tile Installation', subcategory: 'Masonry' } }),
              reason: 'Learning Tile Installation could strengthen your match for 1 near-miss job that requires it.',
              reason_code: { code: 'advisory_learn_skill', params: { skill: { id: 6 }, count: 1 } },
            },
          ],
        })
      }),
      http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
    )
    await i18next.changeLanguage('ne')
    try {
      renderWithProviders(<WorkerOpportunities />)
      await userEvent.click(await screen.findByRole('button', { name: 'किन मिल्यो?' }))

      const { reasons, warnings } = BROKEN
      for (const text of [...reasons.slice(0, 3), ...warnings]) {
        expect(screen.getByText(text)).toHaveAttribute('lang', 'en')
      }
      expect(screen.getByText('कामदार अहिले काम गर्न सक्ने।')).toBeInTheDocument()
      // The skill's own row words its sentence from the skill, not from `reason`.
      const row = screen.getByRole('heading', { name: 'सिक्नुपर्ने थप सीप' }).closest('section')!
      expect(within(row).getByText('Tile Installation')).toBeInTheDocument()

      await act(() => i18next.changeLanguage('en'))
      for (const text of [...reasons, ...warnings]) expect(screen.getByText(text)).toBeInTheDocument()
      expect(requests).toBe(1)
    } finally {
      await act(() => i18next.changeLanguage('en'))
    }
  })
})
