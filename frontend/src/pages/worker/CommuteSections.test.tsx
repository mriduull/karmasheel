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
import { COMMUTE_CONSENT_QUERY_KEY } from '@/hooks/useCommuteConsent'
import { WORKER_PROFILE_QUERY_KEY } from '@/hooks/useWorkerProfile'
import { WORKER_JOB_RECOMMENDATIONS_QUERY_KEY } from '@/hooks/useWorkerJobRecommendations'
import { OPPORTUNITY_ADVISORY_QUERY_KEY } from '@/hooks/useOpportunityAdvisory'
import { en } from '@/i18n/locales/en'
import { ne } from '@/i18n/locales/ne'
import type { CommuteConsent } from '@/types/commute'
import type { WorkerProfile as Profile } from '@/types/profile'
import * as geoapify from '@/lib/geoapify'
import { WorkerProfile } from './Profile'

vi.mock('react-leaflet', () => import('@/test/mocks/reactLeaflet'))
vi.mock('@/lib/geoapify', async (importOriginal) => ({ ...(await importOriginal<typeof geoapify>()) }))

const CONSENT = `${API_ROOT}/profiles/worker/me/commute-consent/`
const AGREED = buildCommuteConsentFixture({
  granted: true, granted_policy_version: 4, granted_at: '2026-07-22T12:00:00Z',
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
      // As the API does: another place ends the agreement.
      if ('latitude' in body && Number(body.latitude) !== Number(saved.latitude)) {
        saved = { ...saved, location_revision: saved.location_revision + 1 }
        if (current.granted) current = { ...current, granted: false, withdrawn_at: '2026-07-23T12:00:00Z' }
      }
      saved = { ...saved, ...body }
      return HttpResponse.json(saved)
    }),
    http.get(CONSENT, () => {
      reads += 1
      return HttpResponse.json(current)
    }),
    http.post(CONSENT, async ({ request }) => {
      const body = (await request.json()) as { reviewed_location: { profile_id: number; location_revision: number } }
      changes.push(['POST consent', body])
      const { profile_id, location_revision } = body.reviewed_location
      if (profile_id !== saved.id || location_revision !== saved.location_revision) {
        return HttpResponse.json(
          { detail: 'Changed.', localization: [{ path: ['detail'], code: 'commute_consent_location_changed', params: {} }] },
          { status: 409 },
        )
      }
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
  return { ...renderWithProviders(<WorkerProfile />, { queryClient }), queryClient, isForgotten, user: userEvent.setup() }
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

/** Testing Library reads the paragraphs of a notice as one line. */
const inOneLine = (text: string) => text.replace(/\s+/g, ' ')

const PLACE = { address: 'Koteshwor, Kathmandu', latitude: 27.6778, longitude: 85.3488 }
const SAVED = { address: PLACE.address, latitude: '27.677800', longitude: '85.348800' }
const review = (section: HTMLElement) => within(section).getByRole('checkbox', { name: en.commute.consent.reviewed })
const locationForm = () => screen.getByText('Your usual starting location for work').closest('form')!

describe('the check of the saved location before the consent', () => {
  it('ends when another place is chosen, and starts again only after that one is saved', async () => {
    vi.spyOn(geoapify, 'reverseGeocode').mockResolvedValue('Baneshwor, Kathmandu')
    const { user } = open(buildCommuteConsentFixture(), SAVED)
    const section = await consentSection()
    await within(section).findByRole('button', { name: 'I agree' })
    await user.click(review(section))
    const form = within(locationForm())
    await user.click(form.getByRole('button', { name: en.location.open }))
    expect(review(section)).toBeChecked() // looking at the map changes nothing

    await user.click(form.getByRole('button', { name: 'Simulate map click' }))
    await form.findByText('Baneshwor, Kathmandu')
    expect(within(section).queryByRole('checkbox')).not.toBeInTheDocument()
    expect(within(section).getByText(en.commute.consent.needsLocation)).toBeInTheDocument()
    expect(within(section).getByRole('button', { name: 'I agree' })).toBeDisabled()
    expect(changes).toEqual([])

    await user.click(form.getByRole('button', { name: 'Save' }))
    expect(await within(section).findByText('Baneshwor, Kathmandu')).toBeInTheDocument()
    expect(review(section)).not.toBeChecked()
    await user.click(review(section))
    await user.click(within(section).getByRole('button', { name: 'I agree' }))
    await within(section).findByText(/^You agreed on/)
    expect(changes.map(([what]) => what)).toEqual(['PATCH profile', 'POST consent'])
    expect(changes[1][1]).toEqual({
      policy_version: 4, reviewed_location: { address: 'Baneshwor, Kathmandu', latitude: 27.7005, longitude: 85.301, profile_id: 3, location_revision: 1 },
    })
  })

  it.each([
    ['another place', 'Simulate map click', true],
    ['no place', 'Clear location', false],
  ])('is needed again after an agreement when %s is saved', async (_, choose, hasPlace) => {
    vi.spyOn(geoapify, 'reverseGeocode').mockResolvedValue('Baneshwor, Kathmandu')
    const { user } = open(AGREED, SAVED)
    const section = await consentSection()
    await within(section).findByText(/^You agreed on/)
    const form = within(locationForm())
    await user.click(form.getByRole('button', { name: en.location.open }))
    await user.click(form.getByRole('button', { name: choose }))
    if (hasPlace) await form.findByText('Baneshwor, Kathmandu')
    // Not saved yet: the agreement for the saved place still stands.
    expect(within(section).getByText(/^You agreed on/)).toBeInTheDocument()

    await user.click(form.getByRole('button', { name: 'Save' }))
    expect(await within(section).findByText(en.server.commute_consent_location_changed)).toBeInTheDocument()
    expect(within(section).queryByText(/^You agreed on/)).not.toBeInTheDocument()
    expect(within(section).getByRole('button', { name: 'I agree' })).toBeDisabled()
    await waitFor(() => expect(reads).toBe(2))
    await waitFor(() => expect(within(section).queryByRole('button', { name: 'Withdraw my agreement' })).not.toBeInTheDocument())
    if (!hasPlace) {
      expect(within(section).queryByRole('checkbox')).not.toBeInTheDocument()
      return
    }
    expect(review(section)).not.toBeChecked()
    await user.click(review(section))
    await user.click(within(section).getByRole('button', { name: 'I agree' }))
    expect(await within(section).findByText(/^You agreed on/)).toBeInTheDocument()
    expect(within(section).queryByText(en.server.commute_consent_location_changed)).not.toBeInTheDocument()
  })

  it('is not needed again when the same place or only the way of travelling is saved', async () => {
    const { user } = open(AGREED, SAVED)
    const section = await consentSection()
    await within(section).findByText(/^You agreed on/)
    await user.click(within(locationForm()).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(reads).toBe(2))
    await user.selectOptions(screen.getByLabelText('How do you usually go to work?'), 'walk')
    await user.click(within(screen.getByLabelText('How do you usually go to work?').closest('form')!).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(changes).toHaveLength(2))
    expect(within(section).getByText(/^You agreed on/)).toBeInTheDocument()
    expect(within(section).queryByRole('checkbox')).not.toBeInTheDocument()
  })

  it('is asked again if another place was saved elsewhere in the meantime', async () => {
    const { user } = open(buildCommuteConsentFixture(), SAVED)
    const section = await consentSection()
    await within(section).findByRole('button', { name: 'I agree' })
    await user.click(review(section))
    server.use(
      http.post(CONSENT, () =>
        HttpResponse.json(
          { detail: 'Changed.', localization: [{ path: ['detail'], code: 'commute_consent_location_changed', params: {} }] },
          { status: 409 },
        ),
      ),
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(buildWorkerProfileFixture({ ...SAVED, address: 'Elsewhere, Lalitpur' })),
      ),
    )
    await user.click(within(section).getByRole('button', { name: 'I agree' }))
    expect(await within(section).findByRole('alert')).toHaveTextContent(en.server.commute_consent_location_changed)
    expect(await within(section).findByText('Elsewhere, Lalitpur')).toBeInTheDocument()
    expect(review(section)).not.toBeChecked()
    expect(within(section).getByRole('button', { name: 'I agree' })).toBeDisabled()
  })

  it('cannot be made without a saved location, and the rest of the profile still works', async () => {
    const { user } = open(buildCommuteConsentFixture(), { address: '', latitude: null, longitude: null })
    const section = await consentSection()
    expect(await within(section).findByRole('button', { name: 'I agree' })).toBeDisabled()
    expect(within(section).queryByRole('checkbox')).not.toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('How do you usually go to work?'), 'walk')
    await user.click(within(screen.getByLabelText('How do you usually go to work?').closest('form')!).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(changes).toEqual([['PATCH profile', { transport_preference: 'walk' }]]))
  })
})

describe('an answer that arrives after something newer', () => {
  const MAP = 'Baneshwor, Kathmandu'
  const ENDED = { ...AGREED, granted: false, withdrawn_at: '2026-07-23T12:00:00Z' }
  const AT_MAP = { address: MAP, latitude: '27.700500', longitude: '85.301000' }

  function gate() {
    let release = () => {}
    const opened = new Promise<void>((resolve) => {
      release = resolve
    })
    return { opened, release }
  }

  /** The answer of `method` waits for `release`. Every GET returns `state.now`.
   * Without an `answer`, the server of `open` handles the request, but only then. */
  function delay(method: 'post' | 'delete', answer: CommuteConsent | null) {
    const { opened, release } = gate()
    const state = { now: answer ?? AGREED, sent: 0 }
    server.use(
      http[method](CONSENT, async () => {
        state.sent += 1
        await opened
        return answer ? HttpResponse.json(answer) : undefined
      }),
    )
    if (answer) {
      server.use(
        http.get(CONSENT, () => {
          reads += 1
          return HttpResponse.json(state.now)
        }),
      )
    }
    return { state, release }
  }

  async function agreeThenDelay(profile: Partial<Profile>, answer: CommuteConsent | null = AGREED) {
    vi.spyOn(geoapify, 'reverseGeocode').mockResolvedValue(MAP)
    const page = open(buildCommuteConsentFixture(), profile)
    const section = await consentSection()
    await within(section).findByRole('button', { name: 'I agree' })
    const delayed = delay('post', answer)
    await page.user.click(review(section))
    await page.user.click(within(section).getByRole('button', { name: 'I agree' }))
    await waitFor(() => expect(delayed.state.sent).toBe(1))
    const form = within(locationForm())
    await page.user.click(form.getByRole('button', { name: en.location.open }))
    const save = async (choose: string) => {
      await page.user.click(form.getByRole('button', { name: choose }))
      if (choose !== 'Clear location') await form.findByText(MAP)
      const before = changes.length
      await page.user.click(form.getByRole('button', { name: 'Save' }))
      await waitFor(() => expect(changes).toHaveLength(before + 1))
      await form.findByText('Saved')
    }
    const settled = () => waitFor(() => expect(page.queryClient.isMutating()).toBe(0))
    return { ...page, ...delayed, section, save, settled }
  }

  function expectNewCheck(section: HTMLElement) {
    expect(within(section).queryByText(/^You agreed on/)).not.toBeInTheDocument()
    expect(within(section).getByRole('status')).toHaveTextContent(en.server.commute_consent_location_changed)
    expect(review(section)).not.toBeChecked()
    expect(within(section).getByRole('button', { name: 'I agree' })).toBeDisabled()
  }

  it('does not restore an agreement that ended when another place was saved', async () => {
    const { state, release, section, save, settled } = await agreeThenDelay(SAVED)
    state.now = ENDED
    await save('Simulate map click')
    await waitFor(() => expect(reads).toBe(2)) // the ended consent is loaded
    await within(section).findByText(MAP)
    expect(within(section).queryByText(/^You agreed on/)).not.toBeInTheDocument()

    release()
    await settled()
    expectNewCheck(section)
  })

  it('does not restore it while the ended consent is still being loaded', async () => {
    const { state, release, section, save, settled } = await agreeThenDelay(SAVED)
    state.now = ENDED
    const slow = gate()
    let slowReads = 0
    server.use(
      http.get(CONSENT, async () => {
        slowReads += 1
        await slow.opened
        return HttpResponse.json(ENDED)
      }),
    )
    await save('Simulate map click')
    await waitFor(() => expect(slowReads).toBe(1))
    release()
    await waitFor(() => expect(slowReads).toBe(2)) // the answer has arrived and was not used
    expect(within(section).queryByText(/^You agreed on/)).not.toBeInTheDocument()
    slow.release()
    await settled()
    expectNewCheck(section)
  })

  it('does not restore it after going back to the first place', async () => {
    const { state, release, section, save, settled } = await agreeThenDelay(AT_MAP)
    state.now = ENDED
    await save('Clear location')
    await save('Simulate map click')
    await waitFor(() => expect(reads).toBe(3))
    release()
    await settled()
    expectNewCheck(section)
    expect(within(section).getByText(MAP)).toBeInTheDocument()
  })

  it('is refused if the server handles it only after going back to the first place', async () => {
    const { user, release, section, save, settled } = await agreeThenDelay(AT_MAP, null)
    await save('Clear location')
    await save('Simulate map click')
    release()
    await settled()
    expect(await within(section).findByRole('alert')).toHaveTextContent(en.server.commute_consent_location_changed)
    expectNewCheck(section)

    await user.click(review(section))
    await user.click(within(section).getByRole('button', { name: 'I agree' }))
    expect(await within(section).findByText(/^You agreed on/)).toBeInTheDocument()
    const sent = changes.filter(([what]) => what === 'POST consent').map(([, body]) => body)
    const place = { address: MAP, latitude: 27.7005, longitude: 85.301 }
    expect(sent).toEqual([0, 2].map((location_revision) => (
      { policy_version: 4, reviewed_location: { ...place, profile_id: 3, location_revision } }
    )))
  })

  it('is read again, and counts, if only the way of travelling was saved meanwhile', async () => {
    const { user, release, section, settled } = await agreeThenDelay(SAVED)
    const select = screen.getByLabelText('How do you usually go to work?')
    await user.selectOptions(select, 'walk')
    await user.click(within(select.closest('form')!).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(changes).toHaveLength(1))
    await within(select.closest('form')!).findByText('Saved')
    release()
    await settled()
    expect(reads).toBe(2)
    expect(within(section).getByText(/^You agreed on/)).toBeInTheDocument()
  })

  it.each([
    ['the same place was changed and changed back', { location_revision: 2 }],
    ['the profile was deleted and made again', { id: 4 }],
  ])('ends a check, too, when %s elsewhere', async (_, change) => {
    const { user, queryClient } = open(buildCommuteConsentFixture(), SAVED)
    const section = await consentSection()
    await within(section).findByRole('button', { name: 'I agree' })
    await user.click(review(section))
    act(() => {
      queryClient.setQueryData(WORKER_PROFILE_QUERY_KEY, buildWorkerProfileFixture({ ...SAVED, ...change }))
    })
    await waitFor(() => expect(review(section)).not.toBeChecked())
    expect(within(section).getByRole('button', { name: 'I agree' })).toBeDisabled()
  })

  it('asks for a new check if the profile was deleted and made again after an agreement', async () => {
    const { queryClient } = open(AGREED, SAVED)
    const section = await consentSection()
    await within(section).findByText(/^You agreed on/)
    act(() => {
      queryClient.setQueryData(WORKER_PROFILE_QUERY_KEY, buildWorkerProfileFixture({ ...SAVED, id: 4 }))
    })
    await within(section).findByText(en.server.commute_consent_location_changed)
    expectNewCheck(section)
  })

  it('does not undo a newer agreement with an old withdrawal', async () => {
    const { user, queryClient } = open(AGREED, SAVED)
    const section = await consentSection()
    const withdraw = await within(section).findByRole('button', { name: 'Withdraw my agreement' })
    const { state, release } = delay('delete', ENDED)
    await user.click(withdraw)
    await waitFor(() => expect(state.sent).toBe(1))
    state.now = { ...AGREED, granted_at: '2026-07-24T12:00:00Z' } // given again in another tab
    await act(() => queryClient.refetchQueries({ queryKey: COMMUTE_CONSENT_QUERY_KEY }))
    release()
    await waitFor(() => expect(queryClient.isMutating()).toBe(0))
    expect(within(section).getByText(/^You agreed on Jul 24/)).toBeInTheDocument()
  })

  it('does not undo a withdrawal with an older reading', async () => {
    const { user, queryClient } = open(AGREED, SAVED)
    const section = await consentSection()
    const withdraw = await within(section).findByRole('button', { name: 'Withdraw my agreement' })
    const slow = gate()
    let asked = 0
    server.use(
      http.get(CONSENT, async () => {
        asked += 1
        await slow.opened
        return HttpResponse.json(AGREED)
      }),
    )
    const reading = queryClient.refetchQueries({ queryKey: COMMUTE_CONSENT_QUERY_KEY })
    await waitFor(() => expect(asked).toBe(1))
    await user.click(withdraw)
    await within(section).findByText(/^Your agreement ended on/)
    slow.release()
    await act(async () => {
      await reading
      await new Promise((resolve) => setTimeout(resolve, 50))
    })
    expect(within(section).getByText(/^Your agreement ended on/)).toBeInTheDocument()
  })
})

describe('the consent for the saved location', () => {
  it('is given only by the button, for the version of the notice beside it', async () => {
    const { user, isForgotten, container } = open(buildCommuteConsentFixture(), SAVED)
    const section = await consentSection()
    expect(await within(section).findByText(/^You have not agreed/)).toBeInTheDocument()
    expect(within(section).queryByRole('button', { name: 'Withdraw my agreement' })).not.toBeInTheDocument()
    const agree = within(section).getByRole('button', { name: 'I agree' })
    // First the worker checks the saved location, which is shown without a map.
    expect(within(section).getByText(en.commute.consent.reviewNotice)).toBeVisible()
    expect(within(section).getByText(PLACE.address)).toBeVisible()
    expect(screen.queryByTestId('location-map')).not.toBeInTheDocument()
    expect(agree).toBeDisabled()
    await user.click(agree)
    expect(changes).toEqual([])
    await user.click(review(section))
    expect(agree).toBeEnabled()
    expect(agree).toHaveAccessibleDescription(inOneLine(en.server.commute_consent_notice))
    expect(await axe(container)).toHaveNoViolations()
    expect(changes).toEqual([])

    await user.click(agree)
    expect(await within(section).findByText(/^You agreed on/)).toBeInTheDocument()
    expect(changes).toEqual([['POST consent', { policy_version: 4, reviewed_location: { ...PLACE, profile_id: 3, location_revision: 0 } }]])
    expect(isForgotten()).toBe(true)
  })

  it('can be withdrawn, which drops old matches', async () => {
    const { user, isForgotten } = open(AGREED)
    const section = await consentSection()
    await user.click(await within(section).findByRole('button', { name: 'Withdraw my agreement' }))
    expect(await within(section).findByText(/^Your agreement ended on/)).toBeInTheDocument()
    expect(within(section).getByRole('button', { name: 'I agree' })).toBeInTheDocument()
    expect(changes).toEqual([['DELETE consent', null]])
    expect(isForgotten()).toBe(true)
  })

  it('names no reason for an agreement that has ended, in both languages', async () => {
    open({ ...AGREED, granted: false, withdrawn_at: '2026-07-23T12:00:00Z' }, SAVED)
    const section = await consentSection()
    const status = await within(section).findByRole('status')
    expect(status).toHaveTextContent(/^Your agreement ended on Jul 23, 2026, .+\.$/)
    await act(() => i18next.changeLanguage('ne'))
    expect(status).toHaveTextContent(/^तपाईंको सहमति .+ मा सकियो।$/)
    expect(status).not.toHaveTextContent('{{')
  })

  it('tells what else is missing for distances', async () => {
    open(AGREED, { latitude: null, longitude: null, transport_preference: 'unspecified' })
    const section = await consentSection()
    expect(await within(section).findByText('To see distances, also save your location above.')).toBeInTheDocument()
    expect(within(section).getByText('To see distances, also choose how you travel above.')).toBeInTheDocument()
  })

  it('does not count for a changed notice', async () => {
    open({ ...AGREED, granted: false, granted_policy_version: 3 })
    const section = await consentSection()
    expect(await within(section).findByText(/^The notice has changed since you agreed/)).toBeInTheDocument()
    expect(within(section).getByRole('button', { name: 'I agree' })).toBeInTheDocument()
    expect(within(section).getByRole('button', { name: 'Withdraw my agreement' })).toBeInTheDocument()
  })

  it('loads a notice that has just changed, and asks again instead of agreeing by itself', async () => {
    const { user } = open(buildCommuteConsentFixture(), SAVED)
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
    await within(section).findByRole('button', { name: 'I agree' })
    await user.click(review(section))
    await user.click(within(section).getByRole('button', { name: 'I agree' }))
    expect(await within(section).findByRole('alert')).toHaveTextContent(en.server.commute_consent_outdated)
    expect(review(section)).not.toBeChecked()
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
    expect(within(section).getByText(inOneLine(ne.server.commute_consent_notice))).toBeInTheDocument()
    expect(within(section).getByRole('button', { name: 'सहमति फिर्ता लिनुहोस्' })).toBeInTheDocument()
    expect(reads).toBe(1)
    expect(changes).toEqual([])
  })
})
