import '@/i18n'
import { beforeEach, describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { axe } from 'jest-axe'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { renderWithProviders, resetAuthStore, setAuthenticatedUser } from '@/test/utils'
import { buildEmployerJobFixture, buildWorkerRecommendationFixture, buildApplicationFixture } from '@/test/fixtures'
import { EmployerRecommendations } from './Recommendations'

const EMPLOYER_USER = {
  id: 2,
  username: 'demo_employer_verified',
  email: 'employer@example.com',
  phone_number: '9811100022',
  role: 'EMPLOYER' as const,
  is_contact_verified: true,
}

function renderAt(id: string) {
  return renderWithProviders(
    <Routes>
      <Route path="/employer/jobs/:id" element={<p>OWNER JOB DETAIL PAGE</p>} />
      <Route path="/employer/jobs/:id/recommendations" element={<EmployerRecommendations />} />
    </Routes>,
    { route: `/employer/jobs/${id}/recommendations` },
  )
}

describe('EmployerRecommendations', () => {
  beforeEach(() => {
    resetAuthStore()
    setAuthenticatedUser(EMPLOYER_USER)
  })

  it('renders several ranked worker candidates for the owned job', async () => {
    server.use(
      http.get(`${API_ROOT}/jobs/5/`, () => HttpResponse.json(buildEmployerJobFixture({ id: 5 }))),
      http.get(`${API_ROOT}/jobs/5/applications/`, () => HttpResponse.json([])),
      http.get(`${API_ROOT}/recommendations/jobs/5/workers/`, () =>
        HttpResponse.json([
          buildWorkerRecommendationFixture({ non_commute_compatibility: 97.79, worker: { id: 3, username: 'demo_worker_electrician' } }),
          buildWorkerRecommendationFixture({ non_commute_compatibility: 75.25, worker: { id: 9, username: 'demo_worker_suresh' } }),
          buildWorkerRecommendationFixture({ non_commute_compatibility: 74.62, worker: { id: 6, username: 'demo_worker_kamal' } }),
        ]),
      ),
    )

    renderAt('5')

    expect(await screen.findByText('demo_worker_electrician')).toBeInTheDocument()
    expect(screen.getByText('demo_worker_suresh')).toBeInTheDocument()
    expect(screen.getByText('demo_worker_kamal')).toBeInTheDocument()

    // The documented top candidate is visibly the strongest score.
    const scores = screen.getAllByText(/^\d+$/).map((el) => Number(el.textContent))
    expect(Math.max(...scores)).toBe(98)
  })

  it('shows the score and reasons breakdown for a candidate', async () => {
    server.use(
      http.get(`${API_ROOT}/jobs/5/`, () => HttpResponse.json(buildEmployerJobFixture({ id: 5 }))),
      http.get(`${API_ROOT}/jobs/5/applications/`, () => HttpResponse.json([])),
      http.get(`${API_ROOT}/recommendations/jobs/5/workers/`, () =>
        HttpResponse.json([buildWorkerRecommendationFixture()]),
      ),
    )

    const user = userEvent.setup()
    renderAt('5')

    await screen.findByText('demo_worker_electrician')
    await user.click(screen.getByRole('button', { name: /why this match/i }))

    expect(await screen.findByText(/matches 2 of 2 required skills/i)).toBeInTheDocument()
    expect(screen.getByText(/mutual fit/i)).toBeInTheDocument()
  })

  it('matches application status by worker ID even for two workers with the same name', async () => {
    server.use(
      http.get(`${API_ROOT}/jobs/5/`, () => HttpResponse.json(buildEmployerJobFixture({ id: 5 }))),
      http.get(`${API_ROOT}/jobs/5/applications/`, () =>
        HttpResponse.json([buildApplicationFixture({ worker_id: 3, worker_username: 'legacy_identifier', worker_display_name: 'Ramesh Thapa', status: 'SHORTLISTED' })]),
      ),
      http.get(`${API_ROOT}/recommendations/jobs/5/workers/`, () =>
        HttpResponse.json([
          buildWorkerRecommendationFixture({ worker: { id: 3, username: 'account:1', display_name: 'Ramesh Thapa' } }),
          buildWorkerRecommendationFixture({ worker: { id: 9, username: 'account:2', display_name: 'Ramesh Thapa' } }),
        ]),
      ),
    )

    renderAt('5')

    expect(await screen.findByText('Already applied to this job:')).toBeInTheDocument()
    expect(screen.getByText('Shortlisted')).toBeInTheDocument()
    expect(screen.getAllByText('Ramesh Thapa')).toHaveLength(2)
    expect(screen.queryByText('account:1')).not.toBeInTheDocument()
  })

  it('says what the score leaves out, and shows no distance and a neutral "not confirmed"', async () => {
    server.use(
      http.get(`${API_ROOT}/jobs/5/`, () => HttpResponse.json(buildEmployerJobFixture({ id: 5 }))),
      http.get(`${API_ROOT}/jobs/5/applications/`, () => HttpResponse.json([])),
      http.get(`${API_ROOT}/recommendations/jobs/5/workers/`, () =>
        HttpResponse.json([
          buildWorkerRecommendationFixture({ commute: 'confirmed', worker: { id: 3 } }),
          buildWorkerRecommendationFixture({ commute: 'not_confirmed', worker: { id: 9, username: 'demo_worker_suresh' } }),
        ]),
      ),
    )

    const user = userEvent.setup()
    const { container } = renderAt('5')

    expect(await screen.findAllByText('out of 100, travel not counted')).toHaveLength(2)
    expect(screen.getByText('The worker has confirmed that they can travel to this workplace.')).toBeInTheDocument()
    expect(
      screen.getByText('Travel to this workplace is not confirmed. This does not mean the worker is unable to travel there.'),
    ).toBeInTheDocument()
    expect(screen.getAllByText(/^Match scores are estimates/)).toHaveLength(1)
    for (const button of screen.getAllByRole('button', { name: /why this match/i })) await user.click(button)
    expect(container).not.toHaveTextContent(/\bkm\b|distance|cannot travel|can't travel/i)
    // The API order is kept: a confirmation must not move anybody.
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
  })

  it('shows the empty state when no candidates match', async () => {
    server.use(
      http.get(`${API_ROOT}/jobs/5/`, () => HttpResponse.json(buildEmployerJobFixture({ id: 5 }))),
      http.get(`${API_ROOT}/jobs/5/applications/`, () => HttpResponse.json([])),
      http.get(`${API_ROOT}/recommendations/jobs/5/workers/`, () => HttpResponse.json([])),
    )

    renderAt('5')

    expect(await screen.findByText('No matching workers yet for this job')).toBeInTheDocument()
  })

  it('shows a retryable error state on API failure', async () => {
    server.use(
      http.get(`${API_ROOT}/jobs/5/`, () => HttpResponse.json(buildEmployerJobFixture({ id: 5 }))),
      http.get(`${API_ROOT}/jobs/5/applications/`, () => HttpResponse.json([])),
      http.get(`${API_ROOT}/recommendations/jobs/5/workers/`, () =>
        HttpResponse.json({ detail: 'Server error' }, { status: 500 }),
      ),
    )

    renderAt('5')

    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })

  it('has no automatically-detectable accessibility violations', async () => {
    server.use(
      http.get(`${API_ROOT}/jobs/5/`, () => HttpResponse.json(buildEmployerJobFixture({ id: 5 }))),
      http.get(`${API_ROOT}/jobs/5/applications/`, () => HttpResponse.json([])),
      http.get(`${API_ROOT}/recommendations/jobs/5/workers/`, () =>
        HttpResponse.json([buildWorkerRecommendationFixture()]),
      ),
    )

    const { container } = renderAt('5')
    await waitFor(() => {
      expect(screen.getByText('demo_worker_electrician')).toBeInTheDocument()
    })

    const results = await axe(container)
    expect(results).toHaveNoViolations()
  })
})
