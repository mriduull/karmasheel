import { beforeEach, describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import i18next from '@/i18n'
import { routeConfig } from '@/routes/router'
import { useAuthStore } from '@/state/authStore'
import {
  buildApplicationFixture,
  buildCommuteConfirmationFixture,
  buildEmployerJobFixture,
  buildEmployerProfileFixture,
  buildJobFixture,
  buildJobRecommendationFixture,
  buildOpportunityAdvisoryFixture,
  buildRatingSummaryFixture,
  buildRoadRecommendationFixture,
  buildUnknownCommuteFixture,
  buildWorkerCandidateFixture,
  buildWorkerProfileFixture,
  buildWorkerRecommendationFixture,
  CATEGORY_FIXTURES,
  CATEGORY_TREE_FIXTURES,
  SUBCATEGORY_FIXTURES,
} from '@/test/fixtures'
import { API_ROOT } from '@/test/msw/handlers'
import { server } from '@/test/msw/server'
import { createTestQueryClient, resetAuthStore, setAuthenticatedUser } from '@/test/utils'
import type { CurrentUser } from '@/types/user'

vi.mock('react-leaflet', () => import('@/test/mocks/reactLeaflet'))

vi.mock('@/lib/geoapify', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/geoapify')>()),
  isGeoapifyConfigured: () => true,
  searchPlaces: vi.fn(),
  reverseGeocode: vi.fn(),
}))
const { GeoapifyError, reverseGeocode, searchPlaces } = await import('@/lib/geoapify')

const WORKER: CurrentUser = {
  id: 1,
  username: 'demo_worker_electrician',
  email: 'electrician@example.com',
  phone_number: '9811100011',
  role: 'WORKER',
  is_contact_verified: true,
}
const EMPLOYER: CurrentUser = { ...WORKER, id: 2, username: 'demo_employer_verified', role: 'EMPLOYER' }

const ANALYSIS = {
  language: 'mixed',
  provider_used: true,
  provider_error: null,
  local_skill_suggestions: [
    { id: 2, name: 'House Wiring', category: 'Construction', subcategory: 'Electrical', input_phrase: 'wiring', requirement: 'required', evidence: 'explicit' },
  ],
  local_skill_review_suggestions: [
    { id: 9, name: 'Panel Repair', category: 'Construction', subcategory: 'Electrical', input_phrase: 'panel', relation: 'related', requirement: 'required', evidence: 'explicit' },
  ],
  esco_skill_suggestions: [
    { concept_uri: 'esco:1', preferred_label: 'install lighting', input_phrase: 'lights', relation: 'equivalent', requirement: 'preferred', evidence: 'explicit', confirmation_eligible: true },
  ],
  occupation_suggestions: [],
  unresolved_terms: ['meter box'],
  negated_skills: [{ phrase: 'painting', normalized_english: 'painting' }],
  contextual_skills: [
    { phrase: 'painting', normalized_english: 'painting', assertion_type: 'negated', assignment_eligible: false, negation_type: 'ability', source_evidence: '', source_evidence_literal: true },
  ],
  requires_confirmation: true,
}

/** Every request the page makes, as "METHOD /path". */
const requests: string[] = []
server.events.on('request:start', ({ request }) => {
  requests.push(`${request.method} ${new URL(request.url).pathname}`)
})

function open(path: string, user: CurrentUser | null = null) {
  if (user) setAuthenticatedUser(user)
  const router = createMemoryRouter(routeConfig, { initialEntries: [path] })
  return render(
    <QueryClientProvider client={createTestQueryClient()}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

const switchTo = (language: 'en' | 'ne') => act(() => i18next.changeLanguage(language))

/** Lets anything a language change could have started, debounces included, run. */
async function requestsAfterSwitch(language: 'en' | 'ne') {
  const before = requests.length
  await switchTo(language)
  await act(() => new Promise((resolve) => setTimeout(resolve, 600)))
  return requests.slice(before)
}

beforeEach(() => {
  resetAuthStore()
  requests.length = 0
  vi.mocked(searchPlaces).mockReset().mockResolvedValue([])
  vi.mocked(reverseGeocode).mockReset().mockResolvedValue('Baneshwor, Kathmandu, Nepal')
  const job = buildEmployerJobFixture()
  const applications = [
    buildApplicationFixture(),
    buildApplicationFixture({ id: 9, job: 6, status: 'WITHDRAWN' }),
    buildApplicationFixture({ id: 10, job: 7, status: 'HIRED' }),
  ]
  const recommendation = {
    ...buildJobRecommendationFixture(),
    reasons: ['Matches 2 of 2 required skills.'],
    warnings: ['Worker location is unavailable; distance could not be calculated.'],
  }
  const get = (path: string, body: object) =>
    http.get(`${API_ROOT}/${path}`, () => HttpResponse.json(body))
  server.use(
    get('taxonomy/tree/', CATEGORY_TREE_FIXTURES),
    get('taxonomy/categories/', CATEGORY_FIXTURES),
    get('taxonomy/subcategories/', SUBCATEGORY_FIXTURES),
    get('jobs/browse/', [buildJobFixture()]),
    get('jobs/browse/5/', buildJobFixture()),
    get('jobs/5/', job),
    get('jobs/5/applications/', applications),
    get('jobs/5/candidates/', [buildWorkerCandidateFixture()]),
    get('jobs/', [job]),
    get('applications/', applications),
    get('applications/commute-confirmations/', [buildCommuteConfirmationFixture({ commute: 'confirmed' })]),
    get('applications/ratings/summary/', buildRatingSummaryFixture()),
    get('profiles/worker/me/', buildWorkerProfileFixture()),
    get('profiles/employer/me/', buildEmployerProfileFixture({ verification_status: 'VERIFIED' })),
    get('recommendations/jobs/', [recommendation]),
    get('recommendations/opportunities/', buildOpportunityAdvisoryFixture()),
    get('recommendations/jobs/5/workers/', [buildWorkerRecommendationFixture()]),
    http.get(`${API_ROOT}/profiles/worker/me/cv/preview/`, () =>
      HttpResponse.html('<p>CV</p>'),
    ),
    http.post(`${API_ROOT}/taxonomy/infer-job-category/`, () =>
      HttpResponse.json({
        category: null, category_name: null, subcategory: null, subcategory_name: null,
        matched_terms: [], suggested_terms: [], confidence: 0,
      }),
    ),
    http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () => HttpResponse.json(ANALYSIS)),
  )
})

/** Names, formats and stored skill names, whatever the language. */
const SAME_IN_BOTH =
  /English|EN|NP|PDF|PAN\/VAT|JPG|PNG|WebP|MB|Enter|Google Gemini|Groq|ESCO|Geoapify|Latitude|Longitude|wiring ghar|wiring at house|House Wiring|Electrical Repair|\(Electrical\)|ghar wiring|demo_\w+|Kathmandu Home Services Pvt\. Ltd\.|CV|Simulate [\w ]+/g

/** Text and accessible names in Latin letters that are not marked as stored
 * data (`lang="en"`), which is how an untranslated string would look. */
function untranslatedText(container: HTMLElement): string[] {
  const found: string[] = []
  const check = (element: Element, text: string | null) => {
    if (!text || element.closest('[lang="en"]')) return
    if (/[A-Za-z]{2}/.test(text.replace(SAME_IN_BOTH, ''))) found.push(text.trim())
  }
  for (const element of container.querySelectorAll('*')) {
    for (const node of element.childNodes) {
      if (node.nodeType === Node.TEXT_NODE) check(element, node.textContent)
    }
    for (const name of ['aria-label', 'placeholder', 'title', 'alt']) {
      check(element, element.getAttribute(name))
    }
  }
  return found
}

const SCREENS: Array<[string, CurrentUser | null, string]> = [
  ['/jobs', null, 'काम खोज्नुहोस्'],
  ['/jobs/5', WORKER, 'House Wiring for New Apartment Block'],
  ['/worker', WORKER, 'नमस्ते, demo_worker_electrician'],
  ['/worker/profile', WORKER, 'मेरो प्रोफाइल'],
  ['/worker/applications', WORKER, 'मेरा आवेदन'],
  ['/worker/recommendations', WORKER, 'तपाईंलाई मिल्ने कामहरू'],
  ['/worker/opportunities', WORKER, 'थप काम पाउने सुझाव'],
  ['/worker/cv', WORKER, 'तपाईंको सीभी'],
  ['/worker/ratings', WORKER, 'तपाईंको रेटिङ'],
  ['/employer', EMPLOYER, 'नमस्ते, demo_employer_verified · Kathmandu Home Services Pvt. Ltd.'],
  ['/employer/jobs', EMPLOYER, 'मेरा कामहरू'],
  ['/employer/jobs/new', EMPLOYER, 'काम राख्नुहोस्'],
  ['/employer/jobs/5', EMPLOYER, 'House Wiring for New Apartment Block'],
  ['/employer/jobs/5/edit', EMPLOYER, 'कामको विवरण बदल्नुहोस्'],
  ['/employer/jobs/5/applications', EMPLOYER, 'आवेदनहरू'],
  ['/employer/jobs/5/candidates', EMPLOYER, 'काम गर्न सक्ने कामदार'],
  ['/employer/jobs/5/recommendations', EMPLOYER, 'यो कामलाई मिल्ने कामदार'],
  ['/employer/profile', EMPLOYER, 'रोजगारदाताको प्रोफाइल'],
  ['/employer/ratings', EMPLOYER, 'तपाईंको रेटिङ'],
]

describe('every screen in Nepali', () => {
  it.each(SCREENS)('%s is fully translated and accessible', async (path, user, heading) => {
    await i18next.changeLanguage('ne')
    const { container } = open(path, user)
    expect(await screen.findByRole('heading', { level: 1, name: heading })).toBeInTheDocument()
    await waitFor(() => expect(container.querySelector('[aria-hidden="true"].animate-pulse')).toBeNull())
    for (const button of screen.queryAllByRole('button', { name: 'किन मिल्यो?' })) {
      await userEvent.click(button)
    }

    expect(untranslatedText(container)).toEqual([])
    // jsdom has no real window for the CV frame, which axe would try to enter.
    expect(await axe(container, { iframes: false })).toHaveNoViolations()
  })

  it.each(['/worker/recommendations', '/worker/opportunities'])('%s is so with road distances too', async (path) => {
    const answer = {
      ranking: 'limited',
      not_checked: 2,
      outside_radius: 1,
      verified: [buildRoadRecommendationFixture()],
      not_verified: [
        buildRoadRecommendationFixture({ job: { id: 6 }, commute: buildUnknownCommuteFixture('no_route') }),
        buildRoadRecommendationFixture({ job: { id: 7 }, commute: buildUnknownCommuteFixture('no_consent') }),
      ],
    }
    server.use(
      http.get(`${API_ROOT}/recommendations/jobs/`, () => HttpResponse.json(answer)),
      http.get(`${API_ROOT}/recommendations/opportunities/`, () => HttpResponse.json({ ...answer, missing_skills: [] })),
    )
    await i18next.changeLanguage('ne')
    const { container } = open(path, WORKER)
    for (const button of await screen.findAllByRole('button', { name: 'किन मिल्यो?' })) {
      await userEvent.click(button)
    }
    expect(untranslatedText(container)).toEqual([])
    expect(await axe(container)).toHaveNoViolations()
  })

  it('shows the search by road distance in Nepali', async () => {
    await i18next.changeLanguage('ne')
    const { container } = open('/jobs', WORKER)
    await userEvent.click(await screen.findByRole('button', { name: 'बाटोको दूरी हेरेर खोज्नुहोस्' }))
    expect(untranslatedText(container)).toEqual([])
    await userEvent.click(screen.getByLabelText('अर्को ठाउँ'))
    await userEvent.click(screen.getByRole('button', { name: 'नक्सामा छान्नुहोस्' }))
    await userEvent.click(screen.getByRole('button', { name: 'खोज्नुहोस्' }))
    expect(untranslatedText(container)).toEqual([])
    expect(await axe(container)).toHaveNoViolations()
  })

  it('leaves explanations without a known code as sent, marked as English', async () => {
    await i18next.changeLanguage('ne')
    open('/worker/recommendations', WORKER)
    await userEvent.click((await screen.findAllByRole('button', { name: 'किन मिल्यो?' }))[0])
    expect(screen.getByText('Matches 2 of 2 required skills.')).toHaveAttribute('lang', 'en')
    expect(screen.getByText(/^Worker location is unavailable/)).toHaveAttribute('lang', 'en')
  })
})

describe('changing language in the middle of a task', () => {
  it('restores English wages and place names after displaying Nepali job cards', async () => {
    const wages = [
      ['800.00', '८००', '800'],
      ['850.00', '८५०', '850'],
      ['900.00', '९००', '900'],
      ['1050.00', '१,०५०', '1,050'],
      ['1250.00', '१,२५०', '1,250'],
    ]
    const jobs = wages.map(([amount], index) =>
      buildJobFixture({
        id: index + 1,
        wage_amount: amount,
        address: index === 0 ? 'Old Baneshwor, Kathmandu' : 'Lazimpat, Kathmandu',
      }),
    )
    server.use(http.get(`${API_ROOT}/jobs/browse/`, () => HttpResponse.json(jobs)))
    open('/jobs')
    await screen.findByText('Rs. 800 / day')
    await switchTo('ne')
    expect(screen.getByText('पुरानो बानेश्वर, काठमाडौं')).toBeInTheDocument()
    for (const [, nepali] of wages) {
      expect(screen.getByText(`रु. ${nepali} / दिन`)).toBeInTheDocument()
    }
    await switchTo('en')
    expect(screen.getByText('Old Baneshwor, Kathmandu')).toBeInTheDocument()
    for (const [, , english] of wages) {
      expect(screen.getByText(`Rs. ${english} / day`)).toBeInTheDocument()
    }
  })

  it('keeps job filters, asks for no jobs again, and localizes wages', async () => {
    const user = userEvent.setup()
    open('/jobs')
    await user.selectOptions(await screen.findByLabelText('Category'), await screen.findByRole('option', { name: CATEGORY_FIXTURES[0].name }))
    await user.selectOptions(screen.getByLabelText('Work type'), 'CONTRACT')
    expect(await screen.findByText('Rs. 1,300 / day')).toBeInTheDocument()

    expect(await requestsAfterSwitch('ne')).toEqual([])
    expect(screen.getByLabelText('कामको क्षेत्र')).toHaveValue(String(CATEGORY_FIXTURES[0].id))
    expect(screen.getByLabelText('कामको प्रकार')).toHaveValue('CONTRACT')
    expect(screen.getByText('रु. १,३०० / दिन')).toBeInTheDocument()
    expect(screen.getByText('House Wiring for New Apartment Block')).toHaveAttribute('lang', 'en')
  })

  it('keeps a partly filled worker profile and its open errors', async () => {
    const user = userEvent.setup()
    open('/worker/profile', WORKER)
    const experience = await screen.findByLabelText('Years of experience')
    await user.clear(experience)
    await user.click(within(experience.closest('form')!).getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Years of experience is required.')).toBeInTheDocument()
    await user.click(screen.getByLabelText('Available for work'))
    const wage = screen.getByLabelText('Expected wage')
    await user.clear(wage)
    await user.type(wage, '1500')
    await user.type(screen.getByLabelText('Your skills'), 'half a phra')

    expect(await requestsAfterSwitch('ne')).toEqual([])
    expect(screen.getByText('कति वर्षको अनुभव छ, लेख्नुहोस्।')).toBeInTheDocument()
    expect(screen.getByLabelText('म अहिले काम गर्न सक्छु')).not.toBeChecked()
    expect(screen.getByLabelText('कति ज्याला चाहनुहुन्छ')).toHaveValue('1500')
    expect(screen.getByLabelText('तपाईंका सीप')).toHaveValue('half a phra')
    expect(useAuthStore.getState()).toMatchObject({ user: WORKER, accessToken: 'test-access-token' })
  })

  it('keeps suggested skills and choices without asking the AI again', async () => {
    let saved: unknown
    server.use(
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        saved = await request.json()
        return HttpResponse.json(buildWorkerProfileFixture())
      }),
    )
    const user = userEvent.setup()
    open('/worker/profile', WORKER)
    await user.type(await screen.findByLabelText('Describe your work experience'), 'I install lights')
    await user.click(screen.getByLabelText(/^I removed names/))
    await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
    const addable = await screen.findByRole('list', { name: 'Not in our skill list yet' })
    await user.click(within(addable).getByRole('button', { name: 'Add' }))

    expect(await requestsAfterSwitch('ne')).toEqual([])
    expect(requests.filter((entry) => entry.includes('analyze-occupational-text'))).toHaveLength(1)
    expect(screen.getByLabelText('तपाईंले गरेको काम आफ्नै शब्दमा लेख्नुहोस्')).toHaveValue('I install lights')
    expect(screen.getByLabelText(/^मैले नाम/)).toBeChecked()

    // The four outcomes stay apart: addable, for review, unresolved, negated.
    const pending = screen.getByRole('list', { name: 'हाम्रो सूचीमा अझै नभएका सीप' })
    expect(within(pending).getByRole('button', { name: 'थपियो' })).toBeDisabled()
    expect(within(pending).getByText('अझै पठाइएको छैन। हेर्न पठाउन सेभ गर्नुहोस्।')).toBeInTheDocument()
    const reviewOnly = screen.getByRole('list', { name: 'उस्तै देखिने सीप, हेर्नका लागि मात्र' })
    expect(reviewOnly).toHaveTextContent('Panel Repair · मिल्दोजुल्दो, तर उही सीप होइन')
    expect(within(reviewOnly).queryByRole('button')).not.toBeInTheDocument()
    const unresolved = screen.getByRole('list', { name: 'पक्का गर्न नसकिएका कुरा' })
    expect(unresolved).toHaveTextContent('“meter box”')
    await user.click(within(unresolved).getByRole('button', { name: 'प्रशासकले जाँच्नका लागि थप्नुहोस्' }))
    expect(within(unresolved).getByText('अझै पठाइएको छैन। हेर्न पठाउन सेभ गर्नुहोस्।')).toBeInTheDocument()
    expect(screen.getByRole('list', { name: '“होइन” भनेको बुझियो, त्यसैले सुझाव दिइएन' })).toHaveTextContent(
      '“painting” · तपाईं यो गर्नुहुन्न भनेर लेखिएको',
    )

    // What is sent does not depend on the interface language.
    const form = screen.getByLabelText('तपाईंका सीप').closest('form')!
    await user.click(within(form).getByRole('button', { name: 'सेभ गर्नुहोस्' }))
    await waitFor(() => expect(saved).toEqual({ skill_input: [], skill_ids: [2], skill_review_input: ['install lighting', 'meter box'] }))
  })

  it('keeps an open analysis error and words it in the new language', async () => {
    server.use(
      http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () => new HttpResponse(null, { status: 503 })),
    )
    const user = userEvent.setup()
    open('/worker/profile', WORKER)
    await user.type(await screen.findByLabelText('Describe your work experience'), 'cook')
    await user.click(screen.getByLabelText(/^I removed names/))
    await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
    expect(await screen.findByText(/You can still add skills manually below/)).toBeInTheDocument()
    await switchTo('ne')
    expect(screen.getByText('केही गडबड भयो — फेरि प्रयास गर्नुहोस्। तल आफैं सीप थप्न भने मिल्छ।')).toBeInTheDocument()
  })

  it('keeps a job form, its skills and validation, and sends the same values', async () => {
    let posted: Record<string, unknown> | undefined
    server.use(
      http.post(`${API_ROOT}/jobs/`, async ({ request }) => {
        posted = (await request.json()) as Record<string, unknown>
        return HttpResponse.json(buildEmployerJobFixture(), { status: 201 })
      }),
    )
    const user = userEvent.setup()
    open('/employer/jobs/new', EMPLOYER)
    await user.type(await screen.findByLabelText('Title'), 'Wire two rooms')
    await user.selectOptions(screen.getByLabelText('Wage type'), 'MONTHLY')
    await user.type(screen.getByLabelText('Required skills'), 'House Wiring{Enter}')
    await user.click(screen.getByRole('button', { name: 'Publish job' }))
    expect(await screen.findByText('Description is required.')).toBeInTheDocument()
    expect(screen.getByText('Select a location for this job.')).toBeInTheDocument()
    await waitFor(() => expect(requests.filter((entry) => entry.includes('infer-job')).length).toBeGreaterThan(0))
    await act(() => new Promise((resolve) => setTimeout(resolve, 400)))

    expect(await requestsAfterSwitch('ne')).toEqual([])
    expect(screen.getByLabelText('कामको नाम')).toHaveValue('Wire two rooms')
    expect(screen.getByLabelText('ज्याला कसरी दिने')).toHaveValue('MONTHLY')
    expect(screen.getByRole('option', { name: 'महिनाको' })).toHaveProperty('selected', true)
    expect(screen.getByRole('list', { name: 'चाहिने सीप — सेभ हुन बाँकी' })).toHaveTextContent('House Wiring')
    expect(screen.getByText('कामको विवरण लेख्नुहोस्।')).toBeInTheDocument()
    expect(screen.getByText('काम गर्ने ठाउँ छान्नुहोस्।')).toBeInTheDocument()

    await user.type(screen.getByLabelText('कस्तो काम गर्नुपर्ने हो, आफ्नै शब्दमा लेख्नुहोस्'), 'Two rooms.')
    await user.selectOptions(screen.getByLabelText('कामको क्षेत्र'), String(CATEGORY_FIXTURES[0].id))
    await user.selectOptions(screen.getByLabelText('क्षेत्रभित्रको काम'), String(SUBCATEGORY_FIXTURES[0].id))
    await user.type(screen.getByLabelText('ज्याला कति'), '25000')
    vi.mocked(reverseGeocode).mockRejectedValue(new GeoapifyError('network', 'x'))
    await user.click(screen.getByRole('button', { name: 'नक्सा खोल्नुहोस् र ठाउँ खोज्नुहोस्' }))
    await user.click(screen.getByRole('button', { name: 'Simulate map click' }))
    // The placeholder address is worded for the reader but saved as before.
    expect(await screen.findByText('नक्सामा छानेको ठाउँ')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'काम राख्नुहोस्' }))
    await waitFor(() =>
      expect(posted).toMatchObject({
        title: 'Wire two rooms',
        description: 'Two rooms.',
        address: 'Selected map location',
        wage_type: 'MONTHLY',
        wage_amount: 25000,
        required_skills_input: ['House Wiring'],
      }),
    )
  })

  it('keeps place search results without searching again', async () => {
    vi.mocked(searchPlaces).mockResolvedValue([
      { placeId: 'p', primaryLabel: 'Patan', secondaryLabel: 'Lalitpur', formatted: 'Patan, Lalitpur', latitude: 27.67, longitude: 85.32 },
    ])
    const user = userEvent.setup()
    open('/worker/profile', WORKER)
    await user.click(await screen.findByRole('button', { name: 'Open map and place search' }))
    await user.type(await screen.findByLabelText('Search an area, landmark or address'), 'Patan')
    expect(await screen.findByText('Lalitpur')).toBeInTheDocument()
    const searches = vi.mocked(searchPlaces).mock.calls.length

    expect(await requestsAfterSwitch('ne')).toEqual([])
    expect(searchPlaces).toHaveBeenCalledTimes(searches)
    expect(reverseGeocode).not.toHaveBeenCalled()
    expect(screen.getByLabelText('ठाउँ, चोक वा ठेगाना खोज्नुहोस्')).toHaveValue('Patan')
    expect(screen.getByText('पाटन')).toBeInTheDocument()
    expect(screen.getByText('ललितपुर')).toBeInTheDocument()
    expect(screen.getByTestId('zoom-control')).toHaveAttribute('title', 'नक्सा ठूलो पार्नुहोस् / नक्सा सानो पार्नुहोस्')
    expect(screen.getByTestId('location-marker')).toHaveAttribute('title', 'नक्सामा छानेको ठाउँ')
  })

  it('keeps an open dialog and its server error', async () => {
    server.use(
      http.patch(`${API_ROOT}/applications/:id/status/`, () => new HttpResponse(null, { status: 500 })),
    )
    const user = userEvent.setup()
    open('/worker/applications', WORKER)
    await user.click(await screen.findByRole('button', { name: 'Withdraw' }))
    const dialog = screen.getByRole('alertdialog', { name: 'Withdraw this application?' })
    await user.click(within(dialog).getByRole('button', { name: 'Withdraw application' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Something went wrong')

    await switchTo('ne')
    const translated = screen.getByRole('alertdialog', { name: 'यो आवेदन फिर्ता लिने?' })
    expect(within(translated).getByRole('alert')).toHaveTextContent('केही गडबड भयो')
    expect(translated).toHaveTextContent('यही काममा फेरि आवेदन दिन पनि मिल्दैन')
    expect(within(translated).getByText('House Wiring for New Apartment Block')).toHaveAttribute('lang', 'en')
  })

  it('keeps a half-written rating', async () => {
    server.use(
      http.get(`${API_ROOT}/applications/`, () =>
        HttpResponse.json([buildApplicationFixture({ status: 'COMPLETED' })]),
      ),
    )
    const user = userEvent.setup()
    open('/worker/applications', WORKER)
    await user.click(await screen.findByRole('button', { name: 'Rate this employer' }))
    await user.click(screen.getByRole('button', { name: '4 stars' }))
    await user.type(screen.getByLabelText('Review (optional)'), 'Paid on ti')

    await switchTo('ne')
    expect(screen.getByRole('button', { name: '४ तारा' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByLabelText('केही लेख्न चाहनुहुन्छ? (नलेखे पनि हुन्छ)')).toHaveValue('Paid on ti')
  })
})

describe('messages from the server', () => {
  it('rewords open match explanations without another request', async () => {
    const recommendation = buildJobRecommendationFixture({
      reasons: ['Matches 1 of 2 required skills.', 'Added later.'],
      reason_codes: [
        { code: 'match_required_skills', params: { matched: 1, total: 2 } },
        { code: 'added_later', params: {} },
      ],
      warnings: ['Missing required skill(s): Tile Installation.'],
      warning_codes: [
        { code: 'match_missing_required_skills', params: { skills: [{ id: 6, name: 'Tile Installation' }] } },
      ],
    })
    server.use(http.get(`${API_ROOT}/recommendations/jobs/`, () => HttpResponse.json([recommendation])))
    open('/worker/recommendations', WORKER)
    await userEvent.click(await screen.findByRole('button', { name: 'Why this match?' }))
    expect(screen.getByText('Matches 1 of 2 required skills.')).toBeInTheDocument()

    expect(await requestsAfterSwitch('ne')).toEqual([])
    expect(screen.getByText('चाहिने २ वटा सीपमध्ये १ वटा मिल्छ।')).toBeInTheDocument()
    expect(screen.getByText('नभएका चाहिने सीप: Tile Installation।')).toBeInTheDocument()
    expect(screen.getByText('Added later.')).toHaveAttribute('lang', 'en')
    await switchTo('en')
    expect(screen.getByText('Missing required skill(s): Tile Installation.')).toBeInTheDocument()
  })

  it('rewords an open profile error that was nested in a list', async () => {
    server.use(
      http.patch(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(
          {
            skill_input: { '1': ['Enter a skill containing at least one letter.'] },
            localization: [{ path: ['skill_input', '1', 0], code: 'skill_needs_letter', params: {} }],
          },
          { status: 400 },
        ),
      ),
    )
    const user = userEvent.setup()
    open('/worker/profile', WORKER)
    const input = await screen.findByLabelText('Your skills')
    await user.type(input, 'wiring{Enter}')
    await user.click(within(input.closest('form')!).getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Enter a skill containing at least one letter.')).toBeInTheDocument()
    // Typing a skill also looks it up after a pause. Let that finish first.
    await act(() => new Promise((resolve) => setTimeout(resolve, 600)))

    expect(await requestsAfterSwitch('ne')).toEqual([])
    expect(screen.getByText('सीपमा कम्तीमा एउटा अक्षर हुनुपर्छ।')).toBeInTheDocument()
  })
})

describe('application statuses in Nepali', () => {
  it('say who withdrew, from each side', async () => {
    await i18next.changeLanguage('ne')
    const worker = open('/worker/applications', WORKER)
    expect(await screen.findByText('तपाईंले फिर्ता लिएको')).toBeInTheDocument()
    expect(screen.getByText('आवेदन दिइएको')).toBeInTheDocument()
    worker.unmount()

    open('/employer/jobs/5/applications', EMPLOYER)
    expect(await screen.findByText('कामदारले फिर्ता लिएको')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'अस्वीकार गर्नुहोस्' }))
    expect(screen.getByRole('alertdialog', { name: 'यो आवेदन अस्वीकार गर्ने?' })).toHaveTextContent(
      'demo_worker_electrician यो कामका लागि छानिएन भनेर राखिनेछ। यो फेरि बदल्न मिल्दैन।',
    )
  })
})

describe('category and skill names', () => {
  const NEPALI: Record<string, string> = {
    'Construction & Repair': 'निर्माण र मर्मत',
    'Domestic & Local Services': 'घरायसी र स्थानीय सेवा',
    Electrical: 'बिजुलीको काम',
    Masonry: 'डकर्मीको काम',
    'House Wiring': 'घरमा बिजुलीको तार जडान',
    'Tile Installation': 'टायल लगाउने',
    // Panel Repair and Electrical Repair have no Nepali name.
  }
  const NAMES = /^(name|category|subcategory|category_name|subcategory_name|skill_name)$/

  /** The same response with the Nepali names the API sends beside the English ones. */
  const withNepali = (value: unknown): unknown => {
    if (Array.isArray(value)) return value.map(withNepali)
    if (value === null || typeof value !== 'object') return value
    return Object.fromEntries(
      Object.entries(value).flatMap(([key, item]) =>
        NAMES.test(key) && typeof item === 'string'
          ? [[key, item], [`${key}_ne`, NEPALI[item] ?? '']]
          : [[key, withNepali(item)]],
      ),
    )
  }

  beforeEach(() => {
    const get = (path: string, body: object) =>
      http.get(`${API_ROOT}/${path}`, () => HttpResponse.json(withNepali(body) as object))
    server.use(
      get('taxonomy/tree/', CATEGORY_TREE_FIXTURES),
      get('taxonomy/categories/', CATEGORY_FIXTURES),
      get('taxonomy/subcategories/', SUBCATEGORY_FIXTURES),
      get('jobs/browse/', [buildJobFixture()]),
      get('jobs/browse/5/', buildJobFixture()),
      get('jobs/5/', buildEmployerJobFixture()),
      get('jobs/', [buildEmployerJobFixture()]),
      get('jobs/5/candidates/', [buildWorkerCandidateFixture()]),
      get('profiles/worker/me/', buildWorkerProfileFixture()),
      get('recommendations/jobs/', [buildJobRecommendationFixture()]),
      get('recommendations/opportunities/', buildOpportunityAdvisoryFixture()),
      get('recommendations/jobs/5/workers/', [buildWorkerRecommendationFixture()]),
      http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () =>
        HttpResponse.json(withNepali(ANALYSIS) as object),
      ),
    )
  })

  const visible = (container: HTMLElement) => container.textContent ?? ''

  it.each<[string, CurrentUser | null, string[]]>([
    ['/', null, ['निर्माण र मर्मत']],
    ['/jobs', null, ['निर्माण र मर्मत', 'बिजुलीको काम']],
    ['/jobs/5', WORKER, ['निर्माण र मर्मत', 'बिजुलीको काम', 'घरमा बिजुलीको तार जडान']],
    ['/worker/profile', WORKER, ['घरमा बिजुलीको तार जडान', 'बिजुलीको काम']],
    ['/worker/recommendations', WORKER, ['निर्माण र मर्मत', 'बिजुलीको काम']],
    ['/worker/opportunities', WORKER, ['टायल लगाउने', 'डकर्मीको काम']],
    ['/employer/jobs', EMPLOYER, ['निर्माण र मर्मत']],
    ['/employer/jobs/5', EMPLOYER, ['निर्माण र मर्मत', 'घरमा बिजुलीको तार जडान']],
    ['/employer/jobs/5/edit', EMPLOYER, ['निर्माण र मर्मत', 'घरमा बिजुलीको तार जडान']],
    ['/employer/jobs/5/candidates', EMPLOYER, ['घरमा बिजुलीको तार जडान']],
    ['/employer/jobs/5/recommendations', EMPLOYER, ['घरमा बिजुलीको तार जडान']],
  ])('%s changes them without another request', async (path, user, expected) => {
    const { container } = open(path, user)
    const englishNames = expected.map((name) => Object.keys(NEPALI).find((key) => NEPALI[key] === name)!)
    await waitFor(() => englishNames.forEach((name) => expect(visible(container)).toContain(name)))
    expected.forEach((name) => expect(visible(container)).not.toContain(name))
    // The job form looks up its skills shortly after it opens.
    await act(() => new Promise((resolve) => setTimeout(resolve, 700)))

    expect(await requestsAfterSwitch('ne')).toEqual([])
    expected.forEach((name) => expect(visible(container)).toContain(name))
    for (const element of container.querySelectorAll('[lang="en"]')) {
      expect(element.textContent).not.toMatch(/\p{Script=Devanagari}/u)
    }
    await switchTo('en')
    expected.forEach((name) => expect(visible(container)).not.toContain(name))
  })

  it('keep a chosen category and send its id', async () => {
    const user = userEvent.setup()
    const searches: string[] = []
    server.events.on('request:start', ({ request }) => {
      if (request.url.includes('jobs/browse')) searches.push(new URL(request.url).search)
    })
    await i18next.changeLanguage('ne')
    open('/jobs')
    const select = await screen.findByLabelText('कामको क्षेत्र')
    await user.selectOptions(select, await screen.findByRole('option', { name: 'निर्माण र मर्मत' }))
    await waitFor(() => expect(searches.at(-1)).toContain('category=1'))
    await switchTo('en')
    expect(select).toHaveValue('1')
    expect(screen.getByRole('option', { name: 'Construction & Repair' })).toHaveProperty('selected', true)
  })

  it('show in a job form, which still sends the English ones', async () => {
    let saved: Record<string, unknown> | undefined
    const inferred: unknown[] = []
    server.use(
      http.patch(`${API_ROOT}/jobs/5/`, async ({ request }) => {
        saved = (await request.json()) as Record<string, unknown>
        return HttpResponse.json(buildEmployerJobFixture())
      }),
      http.post(`${API_ROOT}/taxonomy/infer-job-category/`, async ({ request }) => {
        inferred.push(await request.json())
        return HttpResponse.json({
          category: null, category_name: null, subcategory: null, subcategory_name: null,
          matched_terms: [], suggested_terms: [], confidence: 0,
        })
      }),
    )
    const user = userEvent.setup()
    await i18next.changeLanguage('ne')
    open('/employer/jobs/5/edit', EMPLOYER)
    const required = await screen.findByLabelText('चाहिने सीप')
    await user.type(required, 'conduit bending{Enter}')
    const chips = screen.getByRole('list', { name: 'चाहिने सीप — सेभ हुन बाँकी' })
    expect(within(chips).getByText('घरमा बिजुलीको तार जडान')).toHaveAttribute('lang', 'ne')
    expect(within(chips).getByText('conduit bending')).toHaveAttribute('lang', 'en')
    // No Nepali name: English, and marked so.
    expect(screen.getByText('Electrical Repair')).toHaveAttribute('lang', 'en')

    await user.click(screen.getByRole('button', { name: 'बदलेको सेभ गर्नुहोस्' }))
    await waitFor(() => expect(saved).toBeDefined())
    expect(saved).toMatchObject({ required_skills_input: ['House Wiring', 'conduit bending'] })
    expect(JSON.stringify([saved, inferred])).not.toMatch(/\p{Script=Devanagari}/u)
  })

  it('show for a skill added from the assistant, but not for official ESCO names', async () => {
    const user = userEvent.setup()
    open('/employer/jobs/new', EMPLOYER)
    await user.type(await screen.findByLabelText('Describe the work needed'), 'Must do wiring. Lights preferred.')
    await user.click(screen.getByLabelText(/^I removed names/))
    await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
    for (const button of await screen.findAllByRole('button', { name: /^Add/ })) await user.click(button)
    await act(() => new Promise((resolve) => setTimeout(resolve, 700)))

    expect(await requestsAfterSwitch('ne')).toEqual([])
    expect(screen.getByRole('list', { name: 'चाहिने सीप — सेभ हुन बाँकी' })).toHaveTextContent('घरमा बिजुलीको तार जडान')
    expect(screen.getByRole('list', { name: 'भए राम्रो सीप — सेभ हुन बाँकी' })).toHaveTextContent('install lighting')
    expect(screen.getByText('Panel Repair')).toHaveAttribute('lang', 'en')
  })
})
