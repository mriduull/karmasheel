import i18next from '@/i18n'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { act, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { renderWithProviders, resetAuthStore, setAuthenticatedUser } from '@/test/utils'
import {
  buildCommuteFixture,
  buildJobRecommendationFixture,
  buildMissingSkillAdvisoryFixture,
  buildRoadRecommendationFixture,
  buildUnknownCommuteFixture,
} from '@/test/fixtures'
import { en } from '@/i18n/locales/en'
import { ne } from '@/i18n/locales/ne'
import type { RoadOpportunityAdvisory, RoadRecommendations } from '@/types/recommendation'
import { WorkerOpportunities } from './Opportunities'
import { WorkerRecommendations } from './Recommendations'

const STATES = [
  'no_route', 'imprecise', 'snap_unknown', 'too_far', 'no_consent', 'no_location', 'mode_unspecified',
  'mode_unsupported', 'budget_exhausted', 'temporarily_unavailable', 'not_checked', 'not_calculated', 'visitor_limit',
] as const

const known = buildRoadRecommendationFixture({ job: { id: 5, title: 'Known job' } })
const unknownRow = (state: string, id = 7) =>
  buildRoadRecommendationFixture({ job: { id, title: `Unknown job ${id}` }, commute: buildUnknownCommuteFixture(state) })

let requests: number
function answerWith(path: 'jobs' | 'opportunities', body: object) {
  requests = 0
  server.use(
    http.get(`${API_ROOT}/recommendations/${path}/`, () => {
      requests += 1
      return HttpResponse.json(body)
    }),
    http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
  )
}
const recommendations = (overrides: Partial<RoadRecommendations> = {}): RoadRecommendations => ({
  ranking: 'complete',
  not_checked: 0,
  verified: [known],
  not_verified: [],
  ...overrides,
})
const section = (name: string) => screen.getByRole('heading', { name }).closest('section')!

beforeEach(() => {
  resetAuthStore()
  setAuthenticatedUser({
    id: 1, username: 'demo_worker', email: 'worker@example.com', phone_number: '9811100011', role: 'WORKER', is_contact_verified: true,
  })
})
afterEach(() => act(() => i18next.changeLanguage('en')))

describe('recommendations with road distances', () => {
  it('shows distance, rough time and score of a known way, and keeps applying possible', async () => {
    answerWith('jobs', recommendations())
    const { container } = renderWithProviders(<WorkerRecommendations />)

    expect(await screen.findByText('4.2 km by road · about 13 minutes without traffic')).toBeInTheDocument()
    expect(screen.getByText('Times are estimates. The real time can be longer.')).toBeInTheDocument()
    expect(screen.getByText('91')).toBeInTheDocument()
    expect(screen.getByText('out of 100 match')).toBeInTheDocument()
    expect(screen.getByText('#1')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Apply' })).toBeInTheDocument()
    expect(screen.queryByText(/straight line/)).not.toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('never shows an unknown distance, time or score as 0', async () => {
    answerWith('jobs', recommendations({ ranking: 'limited', not_checked: 1, verified: [], not_verified: [unknownRow('no_route')] }))
    const { container } = renderWithProviders(<WorkerRecommendations />)

    const group = (await screen.findByText('Unknown job 7')).closest('section')!
    expect(within(group).getByText(en.server.commute_state_no_route)).toBeInTheDocument()
    expect(within(group).getByText('88')).toBeInTheDocument()
    expect(within(group).getByText('out of 100, distance not counted')).toBeInTheDocument()
    expect(within(group).queryByText('#1')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /why this match/i }))
    expect(screen.getByText('With the distance, the score would be between 71 and 96.')).toBeInTheDocument()
    expect(screen.getAllByText('Unknown')).toHaveLength(2)
    expect(container).not.toHaveTextContent(/\b0(\.0)? km|\b0 minutes/)
    expect(screen.queryByRole('link', { name: 'Powered by Geoapify' })).not.toBeInTheDocument()
  })

  it.each(STATES)('explains the state %s in both languages', async (state) => {
    answerWith('jobs', recommendations({ verified: [], not_verified: [unknownRow(state)] }))
    renderWithProviders(<WorkerRecommendations />)
    expect(await screen.findByText(en.server[`commute_state_${state}`])).toBeInTheDocument()
    await act(() => i18next.changeLanguage('ne'))
    expect(screen.getByText(ne.server[`commute_state_${state}`])).toBeInTheDocument()
    expect(requests).toBe(1)
  })

  it('shows a job with a state and a ranking from a later version of the API', async () => {
    answerWith('jobs', recommendations({ ranking: 'later', verified: [], not_verified: [unknownRow('later')] }))
    renderWithProviders(<WorkerRecommendations />)
    expect(await screen.findByText('Unknown job 7')).toBeInTheDocument()
    expect(screen.getByText('The road distance is not known.')).toBeInTheDocument()
  })

  it('says a shared reason once and leads to the profile when the profile can solve it', async () => {
    answerWith('jobs', recommendations({
      ranking: 'without_commute', verified: [], not_verified: [unknownRow('no_consent', 7), unknownRow('no_consent', 8)],
    }))
    renderWithProviders(<WorkerRecommendations />)
    expect(await screen.findAllByText(en.server.commute_state_no_consent)).toHaveLength(1)
    expect(screen.getByText('These jobs are shown without distances.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open your profile' })).toHaveAttribute('href', '/worker/profile')
  })

  it('marks a less exact distance and one close to the limit, and leaves out an unknown time', async () => {
    answerWith('jobs', recommendations({
      verified: [buildRoadRecommendationFixture({
        commute: buildCommuteFixture({ confidence: 'reduced', radius: 'borderline', duration_minutes: null }),
      })],
    }))
    renderWithProviders(<WorkerRecommendations />)
    expect(await screen.findByText('4.2 km by road')).toBeInTheDocument()
    expect(screen.getByText(/^The distance is less exact/)).toBeInTheDocument()
    expect(screen.getByText('This is close to the longest distance you chose.')).toBeInTheDocument()
  })

  it('tells that not everything was checked, also when nothing was found', async () => {
    answerWith('jobs', recommendations({ ranking: 'interrupted', not_checked: 2, verified: [] }))
    renderWithProviders(<WorkerRecommendations />)
    expect(await screen.findByText(en.server.commute_ranking_interrupted)).toBeInTheDocument()
    expect(screen.getByText('Jobs whose distance was not checked: 2')).toBeInTheDocument()
    expect(screen.getByText('No job suggestions right now')).toBeInTheDocument()
  })

  it('calls the distance of the old format a straight line, never a road', async () => {
    answerWith('jobs', [buildJobRecommendationFixture()])
    const { container } = renderWithProviders(<WorkerRecommendations />)
    expect(await screen.findByText('2.1 km away in a straight line')).toBeInTheDocument()
    expect(container).not.toHaveTextContent(/by road|Geoapify/)
  })
})

describe('advice with road distances', () => {
  const advice = (overrides: Partial<RoadOpportunityAdvisory> = {}): RoadOpportunityAdvisory => ({
    ranking: 'limited',
    not_checked: 4,
    outside_radius: 1,
    verified: [{ ...known, score_certain: true }],
    not_verified: [{ ...unknownRow('not_checked'), score_certain: false }],
    missing_skills: [
      buildMissingSkillAdvisoryFixture({
        missing_frequency: 2,
        required_frequency: 2,
        job_ids: [5, 7],
        verified_count: 1,
        not_verified_count: 1,
        reason: 'Among the jobs checked …',
        reason_code: {
          code: 'advisory_learn_skill_checked',
          params: { skill: { id: 6, name: 'Tile Installation' }, count: 2 },
        },
      }),
    ],
    ...overrides,
  })

  it('keeps both groups, the counts and the wording for an incomplete check', async () => {
    answerWith('opportunities', advice())
    const { container } = renderWithProviders(<WorkerOpportunities />)

    await screen.findAllByText('Known job')
    expect(section('Road distance known')).not.toHaveTextContent('Unknown job 7')
    expect(section('Jobs with unknown road distance')).toHaveTextContent('This may change once the road distance is known.')
    expect(screen.getByText('Jobs whose distance was not checked: 4')).toBeInTheDocument()
    expect(screen.getByText('Jobs farther than the distance you chose: 1')).toBeInTheDocument()
    const skills = section('Skills that would help')
    expect(skills).toHaveTextContent(
      'Among the jobs checked, learning Tile Installation could strengthen your match for 2 near-miss jobs that require it.',
    )
    expect(skills).toHaveTextContent('Road distance known: 1 · not known: 1')
    expect(within(skills).getByRole('link', { name: 'Unknown job 7' })).toHaveAttribute('href', '/jobs/7')
    expect(await axe(container)).toHaveNoViolations()
  })

  it('does not restrict a complete check, and shows the empty state for an empty one', async () => {
    answerWith('opportunities', advice({
      ranking: 'complete',
      not_checked: 0,
      not_verified: [],
      missing_skills: [buildMissingSkillAdvisoryFixture({ job_ids: [5], verified_count: 1, not_verified_count: 0 })],
    }))
    const { unmount } = renderWithProviders(<WorkerOpportunities />)
    expect(await screen.findByText(/a required skill for 1 job that came close/)).toBeInTheDocument()
    expect(screen.queryByText(/not known:/)).not.toBeInTheDocument()
    unmount()

    answerWith('opportunities', advice({ ranking: 'complete', not_checked: 0, outside_radius: 0, verified: [], not_verified: [], missing_skills: [] }))
    renderWithProviders(<WorkerOpportunities />)
    expect(await screen.findByRole('link', { name: 'View Recommended Jobs' })).toBeInTheDocument()
  })
})
