import i18next from '@/i18n'
import { beforeEach, describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { renderWithProviders, resetAuthStore, setAuthenticatedUser } from '@/test/utils'
import { buildJobRecommendationFixture, buildApplicationFixture } from '@/test/fixtures'
import { WorkerRecommendations } from './Recommendations'

const WORKER_USER = {
  id: 1,
  username: 'demo_worker_electrician',
  email: 'electrician@example.com',
  phone_number: '9811100011',
  role: 'WORKER' as const,
  is_contact_verified: true,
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

describe('WorkerRecommendations', () => {
  beforeEach(() => {
    resetAuthStore()
    setAuthenticatedUser(WORKER_USER)
  })

  it('shows a loading state before results arrive', async () => {
    server.use(
      http.get(`${API_ROOT}/recommendations/jobs/`, async () => {
        await new Promise((resolve) => setTimeout(resolve, 20))
        return HttpResponse.json([])
      }),
      http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
    )

    renderWithProviders(<WorkerRecommendations />)

    expect(document.querySelectorAll('[aria-hidden="true"].animate-pulse').length).toBeGreaterThan(0)
  })

  it('renders several ranked recommendations with scores and reasons', async () => {
    server.use(
      http.get(`${API_ROOT}/recommendations/jobs/`, () =>
        HttpResponse.json([
          buildJobRecommendationFixture({ final_score: 97.79, job: { id: 5, title: 'House Wiring for New Apartment Block' } }),
          buildJobRecommendationFixture({ final_score: 89.67, job: { id: 11, title: 'Electrical Rewiring for Old Bungalow' } }),
          buildJobRecommendationFixture({ final_score: 63.1, job: { id: 12, title: 'Switchboard and Panel Upgrade' } }),
        ]),
      ),
      http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
    )

    const user = userEvent.setup()
    renderWithProviders(<WorkerRecommendations />)

    expect(await screen.findByText('House Wiring for New Apartment Block')).toBeInTheDocument()
    expect(screen.getByText('Electrical Rewiring for Old Bungalow')).toBeInTheDocument()
    expect(screen.getByText('Switchboard and Panel Upgrade')).toBeInTheDocument()
    expect(screen.getByText('98')).toBeInTheDocument()

    await user.click(screen.getAllByRole('button', { name: /why this match/i })[0])
    expect(await screen.findByText(/matches 2 of 2 required skills/i)).toBeInTheDocument()
  })

  it('renders the empty state with a link to browse active jobs', async () => {
    server.use(
      http.get(`${API_ROOT}/recommendations/jobs/`, () => HttpResponse.json([])),
      http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
    )

    renderWithProviders(<WorkerRecommendations />)

    expect(await screen.findByText('No recommended jobs right now')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Browse Jobs' })).toHaveAttribute('href', '/jobs')
  })

  it('shows a retryable error state on a genuine server failure', async () => {
    let callCount = 0
    server.use(
      http.get(`${API_ROOT}/recommendations/jobs/`, () => {
        callCount += 1
        if (callCount === 1) return HttpResponse.json({ detail: 'Server error' }, { status: 500 })
        return HttpResponse.json([buildJobRecommendationFixture()])
      }),
      http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
    )

    const user = userEvent.setup()
    renderWithProviders(<WorkerRecommendations />)

    expect(await screen.findByRole('alert')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Try again' }))

    expect(await screen.findByText('House Wiring for New Apartment Block')).toBeInTheDocument()
  })

  it('shows a profile-completion prompt on a 404 (no worker profile yet)', async () => {
    server.use(
      http.get(`${API_ROOT}/recommendations/jobs/`, () =>
        HttpResponse.json({ detail: 'Worker profile not found.' }, { status: 404 }),
      ),
      http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
    )

    renderWithProviders(<WorkerRecommendations />)

    expect(await screen.findByText('Complete your profile to see matches')).toBeInTheDocument()
  })

  it('links each recommendation to the real public Job Detail page', async () => {
    server.use(
      http.get(`${API_ROOT}/recommendations/jobs/`, () =>
        HttpResponse.json([buildJobRecommendationFixture({ job: { id: 5 } })]),
      ),
      http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
    )

    renderWithProviders(<WorkerRecommendations />)

    const jobLinks = await screen.findAllByRole('link', { name: 'House Wiring for New Apartment Block' })
    expect(jobLinks[0]).toHaveAttribute('href', '/jobs/5')
    expect(screen.getByRole('link', { name: 'View job' })).toHaveAttribute('href', '/jobs/5')
  })

  it('applies to a recommended job through the real application flow', async () => {
    let postBody: unknown = null

    server.use(
      http.get(`${API_ROOT}/recommendations/jobs/`, () =>
        HttpResponse.json([buildJobRecommendationFixture({ job: { id: 5 } })]),
      ),
      http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
      http.post(`${API_ROOT}/applications/`, async ({ request }) => {
        postBody = await request.json()
        return HttpResponse.json(buildApplicationFixture({ id: 20, job: 5 }), { status: 201 })
      }),
    )

    const user = userEvent.setup()
    renderWithProviders(<WorkerRecommendations />)

    await user.click(await screen.findByRole('button', { name: 'Apply' }))

    await waitFor(() => expect(postBody).toMatchObject({ job: 5 }))
    expect(await screen.findByText('Application sent.')).toBeInTheDocument()
  })

  it('has no automatically-detectable accessibility violations', async () => {
    server.use(
      http.get(`${API_ROOT}/recommendations/jobs/`, () => HttpResponse.json([buildJobRecommendationFixture()])),
      http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
    )

    const { container } = renderWithProviders(<WorkerRecommendations />)
    await screen.findByText('House Wiring for New Apartment Block')
    // The recommendation and current-applications queries resolve
    // independently. Wait for the latter's final UI before running axe so
    // its state update cannot land during the accessibility scan.
    await screen.findByRole('button', { name: 'Apply' })

    const results = await axe(container)
    expect(results).toHaveNoViolations()
  })

  it('shows the original English for match explanations with broken codes', async () => {
    let requests = 0
    server.use(
      http.get(`${API_ROOT}/recommendations/jobs/`, () => {
        requests += 1
        return HttpResponse.json([{ ...buildJobRecommendationFixture(), ...BROKEN }])
      }),
      http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
    )
    await i18next.changeLanguage('ne')
    try {
      renderWithProviders(<WorkerRecommendations />)
      await userEvent.click(await screen.findByRole('button', { name: 'किन मिल्यो?' }))

      const { reasons, warnings } = BROKEN
      for (const text of [...reasons.slice(0, 3), ...warnings]) {
        expect(screen.getByText(text)).toHaveAttribute('lang', 'en')
      }
      expect(screen.getByText('कामदार अहिले काम गर्न सक्ने।')).toBeInTheDocument()

      await act(() => i18next.changeLanguage('en'))
      for (const text of [...reasons, ...warnings]) expect(screen.getByText(text)).toBeInTheDocument()
      expect(requests).toBe(1)
    } finally {
      await act(() => i18next.changeLanguage('en'))
    }
  })
})
