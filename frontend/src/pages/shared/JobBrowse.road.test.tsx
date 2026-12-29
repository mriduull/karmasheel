import i18next from '@/i18n'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { renderWithProviders, resetAuthStore, setAuthenticatedUser, watchForResponse } from '@/test/utils'
import {
  buildCommuteFixture,
  buildJobFixture,
  buildUnknownCommuteFixture,
  buildWorkerProfileFixture,
  CATEGORY_FIXTURES,
} from '@/test/fixtures'
import type { CurrentUser } from '@/types/user'
import type { RoadBrowse } from '@/types/job'
import { JobBrowse } from './JobBrowse'

vi.mock('react-leaflet', () => import('@/test/mocks/reactLeaflet'))
vi.mock('@/lib/geoapify', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/geoapify')>()),
  isGeoapifyConfigured: () => true,
  searchPlaces: vi.fn(),
  reverseGeocode: vi.fn(),
}))
const { reverseGeocode } = await import('@/lib/geoapify')

const WORKER: CurrentUser = {
  id: 1,
  username: 'demo_worker',
  email: 'worker@example.com',
  phone_number: '9800000000',
  role: 'WORKER',
  is_contact_verified: true,
}

const ordinary = buildJobFixture({ id: 5, title: 'Ordinary job' })
const near = { job: buildJobFixture({ id: 6, title: 'Near job' }), commute: buildCommuteFixture({ mode: 'walk' }) }
const unknown = {
  job: buildJobFixture({ id: 7, title: 'Unknown job' }),
  commute: buildUnknownCommuteFixture('no_route', 'walk'),
}
const answer = (overrides: Partial<RoadBrowse> = {}): RoadBrowse => ({
  ranking: 'complete',
  not_checked: 0,
  outside_radius: 0,
  retry_after_seconds: null,
  verified: [near],
  not_verified: [],
  ...overrides,
})

interface Sent {
  method: string
  url: URL
  authorization: string | null
  body: unknown
}
/** Every request about jobs or profiles, in order. */
let sent: Sent[]
const roadSearches = () => sent.filter(({ url }) => url.pathname.endsWith('/road/') || url.search.includes('max_distance'))

function mockApi({ road = () => HttpResponse.json(answer()), home = road }: {
  road?: () => Response | Promise<Response>
  home?: () => Response | Promise<Response>
} = {}) {
  const record = async (request: Request) => {
    sent.push({
      method: request.method,
      url: new URL(request.url),
      authorization: request.headers.get('Authorization'),
      body: request.method === 'GET' ? null : await request.json(),
    })
  }
  server.use(
    http.get(`${API_ROOT}/taxonomy/categories/`, () => HttpResponse.json(CATEGORY_FIXTURES)),
    http.get(`${API_ROOT}/taxonomy/subcategories/`, () => HttpResponse.json([])),
    http.get(`${API_ROOT}/profiles/worker/me/`, () =>
      HttpResponse.json(buildWorkerProfileFixture({ transport_preference: 'bicycle' })),
    ),
    http.get(`${API_ROOT}/jobs/browse/`, async ({ request }) => {
      await record(request)
      return request.url.includes('max_distance') ? home() : HttpResponse.json([ordinary])
    }),
    http.post(`${API_ROOT}/jobs/browse/road/`, async ({ request }) => {
      await record(request)
      return road()
    }),
  )
}

function stubPosition(answerWith: (success: (value: unknown) => void, failure: (value: unknown) => void) => void) {
  const getCurrentPosition = vi.fn(answerWith)
  vi.stubGlobal('navigator', { ...navigator, geolocation: { getCurrentPosition } })
  return getCurrentPosition
}
const atPlace = () =>
  stubPosition((success) => success({ coords: { latitude: 27.123456789, longitude: 85.3, accuracy: 25 } }))

async function openPanel(route = '/jobs') {
  const user = userEvent.setup()
  const view = renderWithProviders(<JobBrowse />, { route })
  await screen.findByText('Ordinary job')
  await user.click(screen.getByRole('button', { name: 'Search by road distance' }))
  return { user, ...view }
}

async function fillPlace(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: 'Use where I am now' }))
  await user.selectOptions(screen.getByLabelText('How will you travel?'), 'walk')
  await user.selectOptions(screen.getByLabelText('Longest road distance'), '10')
}
const press = (user: ReturnType<typeof userEvent.setup>) => user.click(screen.getByRole('button', { name: 'Search' }))

beforeEach(() => {
  sent = []
  vi.mocked(reverseGeocode).mockReset()
})
afterEach(async () => {
  vi.unstubAllGlobals()
  resetAuthStore()
  await act(() => i18next.changeLanguage('en'))
})

describe('the ordinary list', () => {
  it('is asked for without a token, because the old backend filters by straight line with one', async () => {
    mockApi()
    setAuthenticatedUser(WORKER)
    renderWithProviders(<JobBrowse />, { route: '/jobs?category=1' })

    expect(await screen.findByText('Ordinary job')).toBeInTheDocument()
    expect(screen.getByText('Not filtered by distance.')).toBeInTheDocument()
    expect(sent).toHaveLength(1)
    expect(sent[0].authorization).toBeNull()
    expect(sent[0].url.search).toBe('?category=1')
  })

  it('offers employers no search by road distance', async () => {
    mockApi()
    setAuthenticatedUser({ ...WORKER, role: 'EMPLOYER' })
    renderWithProviders(<JobBrowse />)

    expect(await screen.findByText('Ordinary job')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Search by road distance' })).not.toBeInTheDocument()
  })
})

describe('a search from another place', () => {
  it('is sent only when the button beside the notice is pressed, with the place in the body', async () => {
    mockApi()
    atPlace()
    const { user } = await openPanel('/jobs?category=1&work_type=CONTRACT')
    await fillPlace(user)
    const button = screen.getByRole('button', { name: 'Search' })
    expect(button).toHaveAccessibleDescription(/^When you press Search, we may send an approximate starting location to Geoapify, an outside company/)
    expect(roadSearches()).toEqual([])

    await user.click(button)

    expect(await screen.findByText('Near job')).toBeInTheDocument()
    expect(roadSearches()).toHaveLength(1)
    expect(roadSearches()[0]).toMatchObject({
      method: 'POST',
      body: { latitude: 27.123457, longitude: 85.3, mode: 'walk', max_distance_km: 10, category: 1, work_type: 'CONTRACT' },
    })
    expect(sent.every(({ url }) => !/lat|lon|27\.1/.test(url.search))).toBe(true)
    expect(screen.getByRole('heading', { name: 'Jobs by road from the place you chose' })).toBeInTheDocument()
    expect(screen.getByText('Within 10 km by road · On foot')).toBeInTheDocument()
    expect(screen.queryByText('Ordinary job')).not.toBeInTheDocument()
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain('27.1')
  })

  it('needs an explicit place, way of travelling and distance', async () => {
    mockApi()
    atPlace()
    const { user } = await openPanel()
    await press(user)
    expect(screen.getByRole('alert')).toHaveTextContent('First choose a place, how you travel and a distance.')
    expect(screen.getByLabelText('How will you travel?')).toHaveValue('')
    expect(roadSearches()).toEqual([])
  })

  it('leaves the profile of a worker alone and starts with their saved location only as an option', async () => {
    mockApi()
    atPlace()
    setAuthenticatedUser(WORKER)
    const { user } = await openPanel()
    await user.click(screen.getByLabelText('Another place'))
    // Their saved way of travelling is not taken over without telling.
    expect(screen.getByLabelText('How will you travel?')).toHaveValue('')
    await fillPlace(user)
    await press(user)
    expect(await screen.findByText('Near job')).toBeInTheDocument()
    expect(sent.filter(({ method }) => method !== 'GET')).toHaveLength(1)
  })

  it('can take a place from the map without sending the exact point to the address lookup', async () => {
    mockApi()
    const { user } = await openPanel()
    // The notice about the map comes before the map, which contacts outside services at once.
    const open = screen.getByRole('button', { name: 'Choose on the map' })
    expect(open).toHaveAccessibleDescription(/^The map and place search use outside services\./)
    expect(screen.getByText(/^The map and place search use outside services\./)).toBeVisible()
    expect(screen.queryByRole('button', { name: /simulate map click/i })).not.toBeInTheDocument()
    await user.click(open)
    expect(screen.getAllByText(/^The map and place search use outside services\./)).toHaveLength(1)
    expect(screen.queryByRole('button', { name: 'Use my current location' })).not.toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: /simulate map click/i }))
    expect(await screen.findByText('A place on the map is chosen.')).toBeInTheDocument()
    expect(reverseGeocode).not.toHaveBeenCalled()
    expect(roadSearches()).toEqual([])
  })

  it('explains a blocked location and still shows all jobs', async () => {
    mockApi()
    stubPosition((_success, failure) => failure({ code: 1, PERMISSION_DENIED: 1 }))
    const { user } = await openPanel()
    await user.click(screen.getByRole('button', { name: 'Use where I am now' }))
    expect(await screen.findByText(/location permission is blocked/i)).toBeInTheDocument()
    expect(screen.getByText('Ordinary job')).toBeInTheDocument()
  })

  it('says that it is working, then keeps both groups apart and tells what was not checked', async () => {
    let finish = () => {}
    mockApi({
      road: async () => {
        await new Promise<void>((resolve) => (finish = resolve))
        return HttpResponse.json(
          answer({ ranking: 'limited', not_checked: 3, outside_radius: 2, retry_after_seconds: 61, not_verified: [unknown] }),
        )
      },
    })
    atPlace()
    const { user, container } = await openPanel()
    await fillPlace(user)
    await press(user)
    expect(await screen.findByText(/Working out road distances/)).toBeInTheDocument()
    expect(screen.queryByText('Ordinary job')).not.toBeInTheDocument()
    await waitFor(() => expect(roadSearches()).toHaveLength(1))
    finish()

    const known = (await screen.findByRole('heading', { name: 'Road distance known' })).closest('section')!
    expect(within(known).getByText('4.2 km by road · about 13 minutes without traffic')).toBeInTheDocument()
    expect(within(known).queryByText('Unknown job')).not.toBeInTheDocument()
    expect(within(known).getByRole('link', { name: 'Powered by Geoapify' })).toBeInTheDocument()
    const rest = screen.getByRole('heading', { name: 'Jobs with unknown road distance' }).closest('section')!
    expect(rest).toHaveTextContent('Unknown job')
    expect(rest).not.toHaveTextContent(/\d km/)
    expect(screen.getByText('Only some jobs were checked. There may be others that suit you better.')).toBeInTheDocument()
    expect(screen.getByText('Jobs whose distance was not checked: 3')).toBeInTheDocument()
    expect(screen.getByText('Jobs farther than the distance you chose: 2')).toBeInTheDocument()
    expect(screen.getByText('You can search by distance again in about 2 minutes.')).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('claims that there are none in range only after a complete search', async () => {
    let ranking = 'complete'
    mockApi({ road: () => HttpResponse.json(answer({ ranking, verified: [] })) })
    atPlace()
    const { user } = await openPanel()
    await fillPlace(user)
    await press(user)
    expect(await screen.findByText('No jobs within this road distance')).toBeInTheDocument()
    ranking = 'interrupted'
    await press(user)
    expect(await screen.findByText(/Not all distances could be worked out/)).toBeInTheDocument()
    expect(screen.queryByText('No jobs within this road distance')).not.toBeInTheDocument()
  })

  it.each([
    ['is off', () => HttpResponse.json(
      { detail: 'Off.', localization: [{ path: ['detail'], code: 'road_browse_off', params: {} }] }, { status: 503 },
    ), 'Searching by road distance is not available now.'],
    ['fails', () => new HttpResponse(null, { status: 502 }), 'Road distances could not be worked out.'],
    ['cannot be reached', () => HttpResponse.error(), /reach the server/i],
  ])('that %s falls back to all jobs without a distance, and is not sent again', async (_, road, message) => {
    mockApi({ road })
    atPlace()
    const { user } = await openPanel('/jobs?category=1')
    await fillPlace(user)
    sent.length = 0
    await press(user)

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(message)
    expect(alert).toHaveTextContent('The jobs below are not filtered by distance.')
    expect(await screen.findByText('Ordinary job')).toBeInTheDocument()
    expect(roadSearches()).toHaveLength(1)
    for (const { url, authorization } of sent.filter(({ method }) => method === 'GET')) {
      expect(url.search).toBe('?category=1')
      expect(authorization).toBeNull()
    }
  })

  describe('that is still running when the panel is closed', () => {
    /** Answers road searches in any order: `finish[0]('Title')` answers the first one. */
    async function startSearch() {
      const finish: ((title: string) => void)[] = []
      mockApi({
        road: () =>
          new Promise<Response>((resolve) => {
            finish.push((title) =>
              resolve(HttpResponse.json(answer({ verified: [{ ...near, job: buildJobFixture({ id: 6, title }) }] }))),
            )
          }),
      })
      atPlace()
      const { user } = await openPanel()
      await fillPlace(user)
      await press(user)
      await waitFor(() => expect(finish).toHaveLength(1))
      expect(screen.getByText(/Working out road distances/)).toBeInTheDocument()
      return { user, finish }
    }
    const settle = () => act(() => new Promise((resolve) => setTimeout(resolve, 50)))

    it('shows all jobs at once and ignores the late answer', async () => {
      const { user, finish } = await startSearch()
      await user.click(screen.getByRole('button', { name: 'Close' }))

      expect(screen.queryByText(/Working out road distances/)).not.toBeInTheDocument()
      expect(screen.getByRole('heading', { name: 'All jobs' })).toBeInTheDocument()
      expect(await screen.findByText('Ordinary job')).toBeInTheDocument()

      const answered = watchForResponse('/jobs/browse/road/')
      finish[0]('Late job')
      await answered()
      await settle()
      expect(screen.queryByText('Late job')).not.toBeInTheDocument()
      expect(screen.getByText('Ordinary job')).toBeInTheDocument()
      expect(screen.queryByRole('alert')).not.toBeInTheDocument()
      expect(roadSearches()).toHaveLength(1)
    })

    it('lets another search start, which the first answer cannot replace', async () => {
      const { user, finish } = await startSearch()
      await user.click(screen.getByRole('button', { name: 'Close' }))
      await user.click(screen.getByRole('button', { name: 'Search by road distance' }))
      expect(screen.getByRole('button', { name: 'Search' })).toBeEnabled()
      await fillPlace(user)
      await press(user)
      await waitFor(() => expect(finish).toHaveLength(2))

      const answered = watchForResponse('/jobs/browse/road/')
      finish[0]('First job')
      await answered()
      await settle()
      expect(screen.queryByText('First job')).not.toBeInTheDocument()
      expect(screen.getByText(/Working out road distances/)).toBeInTheDocument()

      finish[1]('Second job')
      expect(await screen.findByText('Second job')).toBeInTheDocument()
      expect(screen.queryByText(/Working out road distances/)).not.toBeInTheDocument()
      expect(roadSearches()).toHaveLength(2)

      // A finished result is not thrown away with the panel.
      await user.click(screen.getByRole('button', { name: 'Close' }))
      expect(screen.getByText('Second job')).toBeInTheDocument()
    })
  })

  it('ends when another filter is chosen, and is not repeated for a new language', async () => {
    mockApi()
    atPlace()
    const { user } = await openPanel()
    await fillPlace(user)
    await press(user)
    expect(await screen.findByText('Near job')).toBeInTheDocument()
    const before = sent.length
    await act(() => i18next.changeLanguage('ne'))
    expect(screen.getByText('बाटो हुँदै ४.२ किमि · जाम नहुँदा करिब १३ मिनेट')).toBeInTheDocument()
    expect(sent).toHaveLength(before)
    await act(() => i18next.changeLanguage('en'))

    await user.selectOptions(screen.getByLabelText('Work type'), 'CONTRACT')
    expect(await screen.findByText('Ordinary job')).toBeInTheDocument()
    expect(roadSearches()).toHaveLength(1)
  })
})

describe('a search from the saved location', () => {
  const searchFromHome = async () => {
    setAuthenticatedUser(WORKER)
    const view = await openPanel('/jobs?category=1')
    expect(await screen.findByText('You travel: By bicycle')).toBeInTheDocument()
    await view.user.selectOptions(screen.getByLabelText('Longest road distance'), '20')
    await press(view.user)
    return view
  }

  it('sends only the distance, signed in', async () => {
    mockApi()
    await searchFromHome()
    expect(await screen.findByRole('heading', { name: 'Jobs by road from your saved location' })).toBeInTheDocument()
    expect(roadSearches()).toHaveLength(1)
    expect(roadSearches()[0]).toMatchObject({ method: 'GET', authorization: 'Bearer test-access-token' })
    expect(roadSearches()[0].url.search).toBe('?category=1&max_distance_km=20')
  })

  it('leads to the profile if the worker has not agreed', async () => {
    mockApi({
      home: () => HttpResponse.json(answer({
        ranking: 'without_commute',
        verified: [],
        not_verified: [{ ...unknown, commute: buildUnknownCommuteFixture('no_consent') }],
      })),
    })
    await searchFromHome()
    expect(await screen.findByText('Unknown job')).toBeInTheDocument()
    const section = screen.getByRole('heading', { name: 'Jobs with unknown road distance' }).closest('section')!
    expect(within(section).getByRole('link', { name: 'Open your profile' })).toHaveAttribute('href', '/worker/profile')
  })

  it('never shows the straight-line list of a backend with road matching off', async () => {
    mockApi({ home: () => HttpResponse.json([buildJobFixture({ title: 'Straight-line job' })]) })
    await searchFromHome()
    expect(await screen.findByRole('alert')).toHaveTextContent('Searching by road distance is not available now.')
    expect(await screen.findByText('Ordinary job')).toBeInTheDocument()
    expect(screen.queryByText('Straight-line job')).not.toBeInTheDocument()
  })

  it('does not survive logging out', async () => {
    mockApi()
    await searchFromHome()
    expect(await screen.findByText('Near job')).toBeInTheDocument()
    act(() => resetAuthStore())
    expect(await screen.findByText('Ordinary job')).toBeInTheDocument()
    expect(screen.queryByText('Near job')).not.toBeInTheDocument()
  })
})
