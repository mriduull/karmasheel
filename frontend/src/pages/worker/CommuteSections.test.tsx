import i18next from '@/i18n'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { createTestQueryClient, renderWithProviders, resetAuthStore, setAuthenticatedUser } from '@/test/utils'
import { buildCommuteConsentFixture, buildWorkerProfileFixture } from '@/test/fixtures'
import { WORKER_JOB_RECOMMENDATIONS_QUERY_KEY } from '@/hooks/useWorkerJobRecommendations'
import { OPPORTUNITY_ADVISORY_QUERY_KEY } from '@/hooks/useOpportunityAdvisory'
import { en } from '@/i18n/locales/en'
import { ne } from '@/i18n/locales/ne'
import type { CommuteConsent } from '@/types/commute'
import type { WorkerProfile as Profile } from '@/types/profile'
import { WorkerProfile } from './Profile'

vi.mock('react-leaflet', () => import('@/test/mocks/reactLeaflet'))

const CONSENT = `${API_ROOT}/profiles/worker/me/commute-consent/`
const AGREED = buildCommuteConsentFixture({
  granted: true, granted_policy_version: 3, granted_at: '2026-07-22T12:00:00Z',
})

/** Every change that is sent, as [method and path, body]. */
let changes: [string, unknown][]
let reads: number

function open(consent: CommuteConsent, profile: Partial<Profile> = {}) {
  let current = consent
  let saved = buildWorkerProfileFixture({ transport_preference: 'bicycle', ...profile })
  server.use(
    http.get(`${API_ROOT}/taxonomy/tree/`, () => HttpResponse.json([])),
    http.get(`${API_ROOT}/taxonomy/categories/`, () => HttpResponse.json([])),
    http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(saved)),
    http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
      const body = (await request.json()) as Partial<Profile>
      changes.push(['PATCH profile', body])
      saved = { ...saved, ...body }
      return HttpResponse.json(saved)
    }),
    http.get(CONSENT, () => {
      reads += 1
      return HttpResponse.json(current)
    }),
    http.post(CONSENT, async ({ request }) => {
      changes.push(['POST consent', await request.json()])
      current = AGREED
      return HttpResponse.json(current)
    }),
    http.delete(CONSENT, () => {
      changes.push(['DELETE consent', null])
      current = { ...current, granted: false, withdrawn_at: '2026-07-23T12:00:00Z' }
      return HttpResponse.json(current)
    }),
  )
  const queryClient = createTestQueryClient()
  queryClient.setQueryData(WORKER_JOB_RECOMMENDATIONS_QUERY_KEY, [])
  queryClient.setQueryData(OPPORTUNITY_ADVISORY_QUERY_KEY, { near_miss_jobs: [], missing_skills: [] })
  const isForgotten = () =>
    queryClient.getQueryData(WORKER_JOB_RECOMMENDATIONS_QUERY_KEY) === undefined &&
    queryClient.getQueryData(OPPORTUNITY_ADVISORY_QUERY_KEY) === undefined
  return { ...renderWithProviders(<WorkerProfile />, { queryClient }), isForgotten, user: userEvent.setup() }
}
const consentSection = async () =>
  (await screen.findByRole('heading', { name: 'Road distances from your home' })).closest('section')!

beforeEach(() => {
  changes = []
  reads = 0
  setAuthenticatedUser({
    id: 1, username: 'demo_worker', email: 'worker@example.com', phone_number: '9811100011', role: 'WORKER', is_contact_verified: true,
  })
})
afterEach(async () => {
  resetAuthStore()
  await act(() => i18next.changeLanguage('en'))
})

describe('the way of travelling', () => {
  it('is saved alone, without agreeing to anything, and old matches are dropped', async () => {
    const { user, isForgotten } = open(buildCommuteConsentFixture())
    const select = await screen.findByLabelText('How do you usually go to work?')
    expect(select).toHaveValue('bicycle')
    await user.selectOptions(select, 'motorcycle')
    await user.click(within(select.closest('form')!).getByRole('button', { name: 'Save' }))

    expect(await screen.findByText('Saved')).toBeInTheDocument()
    expect(changes).toEqual([['PATCH profile', { transport_preference: 'motorcycle' }]])
    expect(isForgotten()).toBe(true)
  })

  it('can be saved as public transport, which has no road distances', async () => {
    const { user } = open(AGREED)
    await user.selectOptions(await screen.findByLabelText('How do you usually go to work?'), 'transit')
    expect(screen.getByText(en.server.commute_state_mode_unsupported)).toBeInTheDocument()
  })
})

describe('the consent for the saved location', () => {
  it('is given only by the button, for the version of the notice beside it', async () => {
    const { user, isForgotten, container } = open(buildCommuteConsentFixture())
    const section = await consentSection()
    expect(await within(section).findByText(/^You have not agreed/)).toBeInTheDocument()
    expect(within(section).queryByRole('button', { name: 'Withdraw my agreement' })).not.toBeInTheDocument()
    const agree = within(section).getByRole('button', { name: 'I agree' })
    expect(agree).toHaveAccessibleDescription(en.server.commute_consent_notice)
    expect(await axe(container)).toHaveNoViolations()
    expect(changes).toEqual([])

    await user.click(agree)
    expect(await within(section).findByText(/^You agreed on/)).toBeInTheDocument()
    expect(changes).toEqual([['POST consent', { policy_version: 3 }]])
    expect(isForgotten()).toBe(true)
  })

  it('can be withdrawn, which drops old matches', async () => {
    const { user, isForgotten } = open(AGREED)
    const section = await consentSection()
    await user.click(await within(section).findByRole('button', { name: 'Withdraw my agreement' }))
    expect(await within(section).findByText(/^You withdrew your agreement on/)).toBeInTheDocument()
    expect(within(section).getByRole('button', { name: 'I agree' })).toBeInTheDocument()
    expect(changes).toEqual([['DELETE consent', null]])
    expect(isForgotten()).toBe(true)
  })

  it('tells what else is missing for distances', async () => {
    open(AGREED, { latitude: null, longitude: null, transport_preference: 'unspecified' })
    const section = await consentSection()
    expect(await within(section).findByText('To see distances, also save your location above.')).toBeInTheDocument()
    expect(within(section).getByText('To see distances, also choose how you travel above.')).toBeInTheDocument()
  })

  it('does not count for a changed notice', async () => {
    open({ ...AGREED, granted: false, granted_policy_version: 2 })
    const section = await consentSection()
    expect(await within(section).findByText(/^The notice has changed since you agreed/)).toBeInTheDocument()
    expect(within(section).getByRole('button', { name: 'I agree' })).toBeInTheDocument()
    expect(within(section).getByRole('button', { name: 'Withdraw my agreement' })).toBeInTheDocument()
  })

  it('loads a notice that has just changed, and asks again instead of agreeing by itself', async () => {
    const { user } = open(buildCommuteConsentFixture())
    let posts = 0
    server.use(
      http.post(CONSENT, () => {
        posts += 1
        return HttpResponse.json(
          { detail: 'Changed.', localization: [{ path: ['detail'], code: 'commute_consent_outdated', params: {} }] },
          { status: 400 },
        )
      }),
    )
    const section = await consentSection()
    await user.click(await within(section).findByRole('button', { name: 'I agree' }))
    expect(await within(section).findByRole('alert')).toHaveTextContent(en.server.commute_consent_outdated)
    await waitFor(() => expect(reads).toBe(2))
    expect(posts).toBe(1)
    expect(within(section).getByText(/^You have not agreed/)).toBeInTheDocument()
  })

  it('shows an error with a way to try again', async () => {
    const { user } = open(buildCommuteConsentFixture())
    server.use(http.get(CONSENT, () => new HttpResponse(null, { status: 500 }), { once: true }))
    const section = await consentSection()
    expect(await within(section).findByRole('alert')).toBeInTheDocument()
    expect(within(section).queryByRole('button', { name: 'I agree' })).not.toBeInTheDocument()
    await user.click(within(section).getByRole('button', { name: 'Try again' }))
    expect(await within(section).findByRole('button', { name: 'I agree' })).toBeInTheDocument()
  })

  it('changes language with its notice and without requests', async () => {
    open(AGREED)
    const section = await consentSection()
    await within(section).findByText(/^You agreed on/)
    await act(() => i18next.changeLanguage('ne'))
    expect(within(section).getByText(ne.server.commute_consent_notice)).toBeInTheDocument()
    expect(within(section).getByRole('button', { name: 'सहमति फिर्ता लिनुहोस्' })).toBeInTheDocument()
    expect(reads).toBe(1)
    expect(changes).toEqual([])
  })
})
