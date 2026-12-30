import '@/i18n'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { lineWithText, renderWithProviders, resetAuthStore, setAuthenticatedUser } from '@/test/utils'
import { buildWorkerProfileFixture, CATEGORY_TREE_FIXTURES } from '@/test/fixtures'
import { WorkerProfile } from './Profile'

vi.mock('react-leaflet', () => import('@/test/mocks/reactLeaflet'))

vi.mock('@/lib/geoapify', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/geoapify')>()
  return {
    ...actual,
    searchPlaces: vi.fn().mockResolvedValue([]),
    reverseGeocode: vi.fn().mockResolvedValue('Baneshwor, Kathmandu, Nepal'),
  }
})

// Allow for the real 350 ms debounce and an asynchronous MSW round trip.
const PREVIEW_WAIT = { timeout: 5000 }

const WORKER_USER = {
  id: 1,
  username: 'demo_worker_electrician',
  email: 'electrician@example.com',
  phone_number: '9811100011',
  role: 'WORKER' as const,
  is_contact_verified: true,
}

describe('WorkerProfile', () => {
  beforeEach(() => {
    resetAuthStore()
    setAuthenticatedUser(WORKER_USER)
    // A draft may outlive the debounce even when a test only checks Save.
    server.use(http.post(`${API_ROOT}/taxonomy/infer-job-category/`, () =>
      HttpResponse.json({ matched_terms: [], suggested_terms: [] }),
    ))
    URL.createObjectURL = vi.fn(() => 'blob:profile-photo') as unknown as typeof URL.createObjectURL
    URL.revokeObjectURL = vi.fn() as unknown as typeof URL.revokeObjectURL
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('loads and displays the existing profile', async () => {
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(buildWorkerProfileFixture({ address: 'Koteshwor, Kathmandu' })),
      ),
    )

    renderWithProviders(<WorkerProfile />)

    expect(await screen.findByText('Koteshwor, Kathmandu')).toBeInTheDocument()
  })

  it('submits a valid PATCH for the Basics section and shows a saved confirmation', async () => {
    const user = userEvent.setup()
    let capturedBody: unknown = null

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture())),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBody = await request.json()
        return HttpResponse.json(buildWorkerProfileFixture({ experience_years: 7 }))
      }),
    )

    renderWithProviders(<WorkerProfile />)

    const experienceInput = await screen.findByLabelText('Years of experience')
    await user.clear(experienceInput)
    await user.type(experienceInput, '7')

    const basicsForm = experienceInput.closest('form') as HTMLFormElement
    await user.click(within(basicsForm).getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(capturedBody).toEqual({ experience_years: 7 })
    })
    expect(within(basicsForm).getByText('Saved')).toBeInTheDocument()
  })

  it('submits rounded address/latitude/longitude together for a precise map click', async () => {
    const user = userEvent.setup()
    let capturedBody: unknown = null

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(buildWorkerProfileFixture({ address: '', latitude: null, longitude: null })),
      ),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBody = await request.json()
        return HttpResponse.json(
          buildWorkerProfileFixture({ address: 'Baneshwor, Kathmandu, Nepal', latitude: '27.700512', longitude: '85.301046' }),
        )
      }),
    )

    renderWithProviders(<WorkerProfile />)

    await user.click(await screen.findByRole('button', { name: 'Open map and place search' }))
    await user.click(await screen.findByRole('button', { name: 'Simulate precise map click' }))
    await screen.findByText('Baneshwor, Kathmandu, Nepal')

    const locationForm = screen.getByText('Your usual starting location for work').closest('form') as HTMLFormElement
    await user.click(within(locationForm).getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(capturedBody).toEqual({
        address: 'Baneshwor, Kathmandu, Nepal',
        latitude: 27.700512,
        longitude: 85.301046,
      })
    })
    expect(within(locationForm).getByText('Saved')).toBeInTheDocument()
  })

  it('shows a field validation error without calling the API', async () => {
    const user = userEvent.setup()
    let patchCalled = false

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture())),
      http.patch(`${API_ROOT}/profiles/worker/me/`, () => {
        patchCalled = true
        return HttpResponse.json(buildWorkerProfileFixture())
      }),
    )

    renderWithProviders(<WorkerProfile />)

    const experienceInput = await screen.findByLabelText('Years of experience')
    await user.clear(experienceInput)
    await user.type(experienceInput, '-3')

    const basicsForm = experienceInput.closest('form') as HTMLFormElement
    await user.click(within(basicsForm).getByRole('button', { name: 'Save' }))

    expect(await screen.findByText('Enter a whole number, zero or more.')).toBeInTheDocument()
    expect(patchCalled).toBe(false)
  })

  it('displays selected standardized skills from the profile', async () => {
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [{ id: 2, name: 'House Wiring', subcategory: 'Electrical' }],
          }),
        ),
      ),
    )

    renderWithProviders(<WorkerProfile />)

    const selectedList = await screen.findByRole('list', {
      name: 'Selected standardized skills',
    })
    expect(within(selectedList).getByText('House Wiring')).toBeInTheDocument()
    expect(within(selectedList).getByText('Electrical')).toBeInTheDocument()
  })

  it('displays unmatched skill terms returned by a save, without discarding existing skills', async () => {
    const user = userEvent.setup()
    let capturedBody: unknown = null

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [{ id: 2, name: 'House Wiring', subcategory: 'Electrical' }],
          }),
        ),
      ),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBody = await request.json()
        return HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [{ id: 2, name: 'House Wiring', subcategory: 'Electrical' }],
            unmatched_terms: ['cnc machine operation'],
          }),
        )
      }),
    )

    renderWithProviders(<WorkerProfile />)

    const skillInput = await screen.findByLabelText('Your skills')
    await user.type(skillInput, 'cnc machine operation')
    await user.click(screen.getByRole('button', { name: 'Add' }))

    const skillsForm = skillInput.closest('form') as HTMLFormElement
    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))

    // Existing standardized skills travel by ID while only the newly typed
    // phrase is submitted as free text.
    await waitFor(() => {
      expect(capturedBody).toEqual({
        skill_input: ['cnc machine operation'],
        skill_ids: [2],
      })
    })
    expect(await screen.findByText(/we couldn't confidently match/i)).toBeInTheDocument()
    expect(screen.getByText('cnc machine operation')).toBeInTheDocument()
  })

  it('uploads a profile photo as multipart form data', async () => {
    const user = userEvent.setup()
    let capturedBody = ''

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture())),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBody = await request.text()
        return HttpResponse.json(
          buildWorkerProfileFixture({
            profile_photo: '/media/worker_profile_photos/profile.png',
            profile_photo_url: 'http://testserver/media/worker_profile_photos/profile.png',
          }),
        )
      }),
    )

    renderWithProviders(<WorkerProfile />)

    const input = await screen.findByLabelText('Profile photo')
    await user.upload(input, new File(['image bytes'], 'profile.png', { type: 'image/png' }))

    const form = input.closest('form') as HTMLFormElement
    await user.click(within(form).getByRole('button', { name: /upload photo/i }))

    await waitFor(() => {
      expect(capturedBody).toContain('name="profile_photo"')
      expect(capturedBody).toContain('Content-Type: image/png')
    })
    expect(within(form).getByText('Saved')).toBeInTheDocument()
  })

  it('saves only the suggestion the worker confirmed from the assistant', async () => {
    const user = userEvent.setup()
    let capturedBody: unknown = null
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture({ skills: [] }))),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBody = await request.json()
        return HttpResponse.json(buildWorkerProfileFixture())
      }),
      http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () => HttpResponse.json({
          language: 'en', provider_used: true, provider_error: null,
          local_skill_suggestions: [{ id: 5, name: 'Pipe Fitting', category: 'Work', subcategory: 'Plumbing', input_phrase: 'fit pipes', requirement: 'claimed', evidence: 'explicit' }],
          local_skill_review_suggestions: [{
            id: 90, name: 'General Repair', category: 'Work', subcategory: 'General', input_phrase: 'fix things', relation: 'broader',
            requirement: 'unspecified', evidence: 'explicit', confirmation_eligible: false, exact_requirement_eligible: false,
            mapping_status: 'non_equivalent_review_only',
          }],
          esco_skill_suggestions: [], occupation_suggestions: [], unresolved_terms: ['fix things'], negated_skills: [],
          semantic_retrieval: 'used', requires_confirmation: true,
        })),
    )
    renderWithProviders(<WorkerProfile />)
    await user.type(await screen.findByLabelText('Describe your work experience'), 'I fit pipes and fix things')
    await user.click(screen.getByRole('checkbox', { name: /I removed names/ }))
    await user.click(screen.getByRole('button', { name: 'Suggest skills' }))

    const review = await screen.findByRole('list', { name: 'Similar skills, for review only' })
    expect(within(review).queryByRole('button')).not.toBeInTheDocument()
    expect(capturedBody).toBeNull()
    const suggestion = screen.getByText(lineWithText(/Pipe Fitting · from your description/)).closest('li') as HTMLElement
    await user.click(within(suggestion).getByRole('button', { name: 'Add' }))

    const form = screen.getByLabelText('Your skills').closest('form') as HTMLFormElement
    await user.click(within(form).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(capturedBody).toMatchObject({ skill_input: ['Pipe Fitting'] }))
    expect(JSON.stringify(capturedBody)).not.toContain('General Repair')
  })

  it('queues the original unconfirmed phrase for admin review only on save', async () => {
    const user = userEvent.setup()
    const bodies: unknown[] = []
    const profile = buildWorkerProfileFixture({ skills: [], skill_matches: [] })
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(profile)),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        bodies.push(await request.json())
        return HttpResponse.json({ ...profile, unmatched_terms: ['play cricket'] })
      }),
      http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () => HttpResponse.json({
        language: 'en', provider_used: true, provider_error: null,
        local_skill_suggestions: [], esco_skill_suggestions: [], occupation_suggestions: [],
        unresolved_terms: ['play cricket', 'clean rooms'], negated_skills: [], requires_confirmation: true,
        contextual_skills: [{
          phrase: 'play cricket', normalized_english: 'cricket playing', assertion_type: 'positive_worker_ability',
          assignment_eligible: true, source_evidence: 'play cricket', source_evidence_literal: true,
        }],
      })),
    )
    renderWithProviders(<WorkerProfile />)
    await user.type(await screen.findByLabelText('Describe your work experience'), 'I know how to play cricket, and clean rooms.')
    await user.click(screen.getByRole('checkbox', { name: /I removed names/ }))
    const analyze = async () => {
      await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
      const text = await screen.findByText('“play cricket” (read as “cricket playing”)')
      return within(text.closest('li') as HTMLElement)
    }
    const row = await analyze()
    const add = () => row.getByRole('button', { name: 'Add for admin review' })
    expect(add()).toHaveAccessibleDescription('“play cricket” (read as “cricket playing”)')
    await user.click(add())
    expect(row.getByText(/Not submitted yet/)).toBeInTheDocument()
    expect(screen.queryByText(/skill is ready to save/)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Remove play cricket' }))
    await user.click(add())
    const repeated = await analyze()
    expect(repeated.queryByRole('button')).not.toBeInTheDocument()
    expect(bodies).toHaveLength(0)

    const form = screen.getByLabelText('Your skills').closest('form') as HTMLFormElement
    await user.click(within(form).getByRole('button', { name: 'Save' }))
    expect(await repeated.findByText('Sent for review')).toBeInTheDocument()
    expect(bodies).toEqual([{ skill_input: [], skill_ids: [], skill_review_input: ['play cricket'] }])
    expect(screen.getByText('Review request recorded')).toBeInTheDocument()
  })

  it('keeps confirmed skills through repeated analyses, a save and a reload', async () => {
    const user = userEvent.setup()
    const wiring = { id: 2, name: 'House Wiring', subcategory: 'Electrical' }
    const pipes = { id: 5, name: 'Pipe Fitting', subcategory: 'Plumbing' }
    let stored = buildWorkerProfileFixture({ skills: [wiring] })
    const bodies: Array<Record<string, unknown>> = []
    const previewed: string[][] = []
    const local = (skill: typeof wiring) => ({ ...skill, category: 'Work', input_phrase: skill.name, requirement: 'claimed', evidence: 'explicit' })
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(stored)),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        bodies.push((await request.json()) as Record<string, unknown>)
        stored = buildWorkerProfileFixture({ skills: [wiring, pipes] })
        return HttpResponse.json(stored)
      }),
      http.post(`${API_ROOT}/taxonomy/infer-job-category/`, async ({ request }) => {
        previewed.push(((await request.json()) as { required_skills: string[] }).required_skills)
        return HttpResponse.json({ matched_terms: [], suggested_terms: [] })
      }),
      http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () => HttpResponse.json({
        language: 'en', provider_used: true, provider_error: null,
        local_skill_suggestions: [local(wiring), local(pipes)],
        esco_skill_suggestions: [{
          concept_uri: 'esco:1', preferred_label: 'lay pipe installation', input_phrase: 'lay pipes', relation: 'equivalent',
          requirement: 'claimed', evidence: 'explicit', confirmation_eligible: true, exact_requirement_eligible: false,
          mapping_status: 'equivalent_pending_confirmation',
        }],
        occupation_suggestions: [], unresolved_terms: [], negated_skills: [], requires_confirmation: true,
      })),
    )
    const view = renderWithProviders(<WorkerProfile />)
    await user.type(await screen.findByLabelText('Describe your work experience'), 'I do wiring and pipes')
    await user.click(screen.getByRole('checkbox', { name: /I removed names/ }))
    const row = (text: RegExp) => within(screen.getByText(lineWithText(text)).closest('li') as HTMLElement)
    const analyze = async () => {
      await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
      await screen.findByText(lineWithText(/Pipe Fitting · from your description/))
    }

    await analyze()
    // Already on the profile, so there is nothing to add.
    expect(row(/House Wiring · from your description/).getByRole('button')).toBeDisabled()
    await user.click(row(/Pipe Fitting · from your description/).getByRole('button', { name: 'Add' }))
    await analyze()
    expect(row(/Pipe Fitting · from your description/).getByRole('button', { name: 'Added' })).toBeDisabled()

    // A removed skill can be added again.
    await user.click(screen.getByRole('button', { name: 'Remove Pipe Fitting' }))
    await user.click(row(/Pipe Fitting · from your description/).getByRole('button', { name: 'Add' }))
    await user.click(row(/lay pipe installation · from your description/).getByRole('button', { name: 'Add' }))

    expect(screen.getByText(/our team will be asked to review “lay pipe installation”/)).toBeInTheDocument()
    expect(screen.getByText(/^1 skill is ready to save/)).toBeInTheDocument()
    expect(screen.queryByText('Review request recorded')).not.toBeInTheDocument()

    // An ESCO label waits for review, so it is never matched to a local skill.
    await screen.findByRole('region', { name: 'Skill matches for Pipe Fitting' }, PREVIEW_WAIT)
    expect(previewed.at(-1)).toEqual(['Pipe Fitting'])
    expect(screen.queryByRole('region', { name: /lay pipe installation/ })).not.toBeInTheDocument()

    const form = screen.getByLabelText('Your skills').closest('form') as HTMLFormElement
    await user.click(within(form).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(bodies).toHaveLength(1))
    expect(bodies[0]).toEqual({
      skill_input: ['Pipe Fitting'], skill_ids: [2], skill_review_input: ['lay pipe installation'],
    })
    // Only a successful save turns "not submitted yet" into "sent".
    expect(await screen.findByText('Review request recorded')).toBeInTheDocument()
    expect(row(/lay pipe installation · from your description/).getByText('Sent for review')).toBeInTheDocument()
    expect(screen.queryByText(/Not submitted yet/)).not.toBeInTheDocument()

    view.unmount()
    renderWithProviders(<WorkerProfile />)
    const saved = await screen.findByRole('list', { name: 'Selected standardized skills' })
    expect(within(saved).getAllByRole('listitem')).toHaveLength(2)
  })

  it('does not call a saved local skill a pending review when an ESCO suggestion shares its name', async () => {
    const user = userEvent.setup()
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(buildWorkerProfileFixture({ skills: [{ id: 5, name: 'Pipe Fitting', subcategory: 'Plumbing' }] })),
      ),
      http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () => HttpResponse.json({
        language: 'en', provider_used: true, provider_error: null, local_skill_suggestions: [],
        esco_skill_suggestions: [{
          concept_uri: 'esco:1', preferred_label: 'pipe fitting', input_phrase: 'pipes', relation: 'equivalent',
          requirement: 'claimed', evidence: 'explicit', confirmation_eligible: true, exact_requirement_eligible: false,
          mapping_status: 'equivalent_pending_confirmation',
        }],
        occupation_suggestions: [], unresolved_terms: [], negated_skills: [], requires_confirmation: true,
      })),
    )
    renderWithProviders(<WorkerProfile />)
    await user.type(await screen.findByLabelText('Describe your work experience'), 'pipes')
    await user.click(screen.getByRole('checkbox', { name: /I removed names/ }))
    await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
    const row = within(await screen.findByRole('list', { name: 'Not in our skill list yet' }))
    expect(row.getByRole('button', { name: 'Added' })).toBeDisabled()
    expect(row.queryByText(/Not submitted yet/)).not.toBeInTheDocument()
  })

  it('explains how to compare skill matches before saving', async () => {
    const user = userEvent.setup()

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(buildWorkerProfileFixture({ skills: [] })),
      ),
    )

    renderWithProviders(<WorkerProfile />)

    const skillInput = await screen.findByLabelText('Your skills')
    expect(skillInput).toHaveAccessibleDescription(
      'Press Add or Enter to compare matches. Choose a skill or leave the phrase for automatic matching when you save.',
    )

    await user.type(skillInput, 'ghar wiring')
    await user.click(screen.getByRole('button', { name: 'Add' }))

    expect(screen.getByRole('list', { name: 'Your skills waiting to be saved' }))
      .toHaveTextContent('ghar wiring')
    const skillsSection = screen.getByRole('heading', { name: /^Skills$/ }).closest('section') as HTMLElement
    expect(within(skillsSection).getByRole('status')).toHaveTextContent(
      'Checking skill matches…',
    )
  })

  it('shows ranked matches and saves a chosen alternative by ID', async () => {
    const user = userEvent.setup()
    let inferenceBody: unknown = null
    let savedBody: unknown = null

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(buildWorkerProfileFixture({ skills: [] })),
      ),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        savedBody = await request.json()
        return HttpResponse.json(buildWorkerProfileFixture())
      }),
      http.post(`${API_ROOT}/taxonomy/infer-job-category/`, async ({ request }) => {
        inferenceBody = await request.json()
        return HttpResponse.json({
          category: 1,
          category_name: 'Construction & Repair',
          subcategory: 4,
          subcategory_name: 'Plumbing',
          confidence: 100,
          matched_terms: [
            {
              term: 'bathroom fixture installation',
              source: 'required_skill',
              skill_id: 20,
              skill_name: 'Bathroom Fitting Installation',
              category: 1,
              category_name: 'Construction & Repair',
              subcategory: 4,
              subcategory_name: 'Plumbing',
              confidence: 100,
              method: 'exact_alias',
              is_confident_match: true,
              suggestions: [
                {
                  id: 20,
                  name: 'Bathroom Fitting Installation',
                  subcategory: 'Construction & Repair - Plumbing',
                  confidence: 100,
                },
                {
                  id: 21,
                  name: 'Tile Installation',
                  subcategory: 'Construction & Repair - Masonry',
                  confidence: 70,
                },
              ],
            },
          ],
          suggested_terms: [],
        })
      }),
    )

    renderWithProviders(<WorkerProfile />)

    const skillInput = await screen.findByLabelText('Your skills')
    await user.type(skillInput, 'bathroom fixture installation')
    await user.click(screen.getByRole('button', { name: 'Add' }))

    await waitFor(() => {
      expect(inferenceBody).toEqual({
        title: '',
        description: '',
        required_skills: ['bathroom fixture installation'],
        preferred_skills: [],
      })
    }, PREVIEW_WAIT)

    const choices = await screen.findByRole('region', { name: 'Skill matches for bathroom fixture installation' }, PREVIEW_WAIT)
    expect(within(choices).getByText(/best match/i)).toBeVisible()
    expect(within(choices).getByRole('button', { name: /Use Bathroom Fitting Installation.*100% match/ })).toBeVisible()
    expect(within(choices).getByText('Construction & Repair → Plumbing')).toBeVisible()
    await user.click(within(choices).getByRole('button', { name: /Use Tile Installation.*70% match/ }))
    expect(screen.queryByText(/best match/i)).not.toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Selected standardized skills' })).toHaveTextContent('Tile Installation')
    await user.click(within(skillInput.closest('form')!).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(savedBody).toEqual({ skill_input: [], skill_ids: [21] }))
  })

  it.each(['wiring ghar', 'wiring at house'])('lets the worker confirm a reordered phrase %s without duplicating a saved skill', async (term) => {
    const user = userEvent.setup()
    const houseWiring = { id: 2, name: 'House Wiring', category: 'Construction', subcategory: 'Electrical' }
    let body: unknown = null
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture({ skills: [houseWiring] }))),
      http.post(`${API_ROOT}/taxonomy/infer-job-category/`, () => HttpResponse.json({
        matched_terms: [{
          term, source: 'required_skill', skill_id: 2, skill_name: 'House Wiring',
          category_name: 'Construction', subcategory_name: 'Electrical',
          method: 'token_match', confidence: 99, is_confident_match: true,
          suggestions: [{ ...houseWiring, confidence: 99 }],
        }],
        suggested_terms: [],
      })),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        body = await request.json()
        return HttpResponse.json(buildWorkerProfileFixture({ skills: [houseWiring] }))
      }),
    )
    renderWithProviders(<WorkerProfile />)
    const input = await screen.findByLabelText('Your skills')
    await user.type(input, `${term}{Enter}`)
    const best = await screen.findByRole('button', { name: /Use House Wiring.*99% match/ }, PREVIEW_WAIT)
    await user.click(best)
    expect(screen.queryByRole('list', { name: 'Your skills waiting to be saved' })).not.toBeInTheDocument()
    await user.click(within(input.closest('form')!).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(body).toEqual({ skill_input: [], skill_ids: [2] }))
  })

  it('lets the worker decline even an exact match and undo before sending only the original phrase for review', async () => {
    const user = userEvent.setup()
    const existing = { id: 8, name: 'Panel Wiring', subcategory: 'Electrical' }
    let body: unknown = null
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture({ skills: [existing] }))),
      http.post(`${API_ROOT}/taxonomy/infer-job-category/`, () => HttpResponse.json({
        matched_terms: [{
          term: 'House Wiring', source: 'required_skill', skill_id: 2, skill_name: 'House Wiring',
          category_name: 'Construction', subcategory_name: 'Electrical', method: 'exact_name',
          confidence: 100, is_confident_match: true, suggestions: [],
        }],
        suggested_terms: [],
      })),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        body = await request.json()
        return HttpResponse.json(buildWorkerProfileFixture({ skills: [existing], unmatched_terms: ['House Wiring'] }))
      }),
    )
    renderWithProviders(<WorkerProfile />)
    const input = await screen.findByLabelText('Your skills')
    await user.type(input, 'House Wiring{Enter}')
    const decline = () => screen.findByRole('button', { name: 'Not the job I was looking for' }, PREVIEW_WAIT)
    await user.click(await decline())
    expect(screen.queryByRole('button', { name: /Use House Wiring/ })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Cancel review for House Wiring' }))
    await user.click(await decline())
    expect(body).toBeNull()
    await user.click(within(input.closest('form')!).getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Review request recorded')).toBeVisible()
    expect(body).toEqual({ skill_input: [], skill_ids: [8], skill_review_input: ['House Wiring'] })
  })

  it('shows an opt-out for an unknown phrase and clears old results when chips change', async () => {
    const user = userEvent.setup()
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture({ skills: [] }))),
      http.post(`${API_ROOT}/taxonomy/infer-job-category/`, () =>
        HttpResponse.json({ matched_terms: [], suggested_terms: [] }),
      ),
    )
    renderWithProviders(<WorkerProfile />)
    const input = await screen.findByLabelText('Your skills')
    await user.type(input, 'unknown trade{Enter}')
    const choices = await screen.findByRole('region', { name: 'Skill matches for unknown trade' }, PREVIEW_WAIT)
    expect(choices).toHaveTextContent('No close match')
    expect(within(choices).getByRole('button', { name: 'Not the job I was looking for' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Remove unknown trade' }))
    expect(choices).not.toBeInTheDocument()
  })

  it('displays the throttle message, keeps the phrase and offers an explicit retry', async () => {
    const user = userEvent.setup()
    let calls = 0
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture({ skills: [] }))),
      http.post(`${API_ROOT}/taxonomy/infer-job-category/`, () => {
        calls += 1
        if (calls === 1) return HttpResponse.json({ detail: 'Try again in 30 seconds.' }, { status: 429 })
        return HttpResponse.json({ matched_terms: [], suggested_terms: [] })
      }),
    )
    renderWithProviders(<WorkerProfile />)
    const input = await screen.findByLabelText('Your skills')
    await user.type(input, 'wiring ghar{Enter}')
    const alert = await screen.findByRole('alert', {}, PREVIEW_WAIT)
    expect(alert).toHaveTextContent('Try again in 30 seconds.')
    expect(screen.getByRole('button', { name: 'Remove wiring ghar' })).toBeVisible()
    await user.click(within(alert).getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText(/No close match/)).toBeVisible()
    expect(calls).toBe(2)
  })

  it('rejects punctuation and numbers while preserving a skill written in Nepali', async () => {
    const user = userEvent.setup()
    const save = vi.fn()
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture({ skills: [] }))),
      http.patch(`${API_ROOT}/profiles/worker/me/`, () => {
        save()
        return HttpResponse.json(buildWorkerProfileFixture())
      }),
    )
    renderWithProviders(<WorkerProfile />)
    const input = await screen.findByLabelText('Your skills')
    await user.type(input, 'घर वायरिङ{Enter}123 !!!')
    await user.click(within(input.closest('form')!).getByRole('button', { name: 'Save' }))
    expect(input).toHaveAccessibleDescription(/Enter a skill containing at least one letter/i)
    expect(screen.getByRole('list', { name: 'Your skills waiting to be saved' })).toHaveTextContent('घर वायरिङ')
    expect(save).not.toHaveBeenCalled()
  })

  it.each(['WIRING   GHAR', 'wiring—ghar!'])('does not save a duplicate draft formatted as %s', async (duplicate) => {
    const user = userEvent.setup()
    const save = vi.fn()
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture({ skills: [] }))),
      http.patch(`${API_ROOT}/profiles/worker/me/`, () => {
        save()
        return HttpResponse.json(buildWorkerProfileFixture())
      }),
    )
    renderWithProviders(<WorkerProfile />)
    const input = await screen.findByLabelText('Your skills')
    await user.type(input, 'wiring ghar{Enter}' + duplicate)
    await user.click(within(input.closest('form')!).getByRole('button', { name: 'Save' }))
    expect(screen.getByText('You already added that skill.')).toBeVisible()
    expect(save).not.toHaveBeenCalled()
  })

  it('expands a matched skill to show taxonomy, score, and alternative matches', async () => {
    const user = userEvent.setup()

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [
              {
                id: 2,
                name: 'House Wiring',
                category: 'Construction & Repair',
                subcategory: 'Electrical',
              },
            ],
            skill_matches: [
              {
                input_term: 'ghar wiring',
                method: 'exact_alias',
                confidence: 100,
                matched_skill_was_selected: false,
                matched_skill: {
                  id: 2,
                  name: 'House Wiring',
                  category: 'Construction & Repair',
                  subcategory: 'Electrical',
                },
                suggestions: [
                  {
                    id: 2,
                    name: 'House Wiring',
                    category: 'Construction & Repair',
                    subcategory: 'Electrical',
                    confidence: 100,
                  },
                  {
                    id: 4,
                    name: 'Electrical Repair',
                    category: 'Construction & Repair',
                    subcategory: 'Electrical',
                    confidence: 74.4,
                  },
                ],
              },
            ],
          }),
        ),
      ),
    )

    renderWithProviders(<WorkerProfile />)

    const matchedSkill = await screen.findByRole('button', { name: /house wiring.*100% match/i })
    expect(matchedSkill).toHaveTextContent('Construction & Repair → Electrical')
    await user.click(matchedSkill)

    const details = screen.getByRole('region', { name: 'Match details for House Wiring' })
    expect(details).toHaveTextContent('“ghar wiring” matched to House Wiring with a 100% score.')
    expect(within(details).getByRole('button', { name: 'Electrical Repair (74%)' }))
      .toBeInTheDocument()
  })

  it('saves a typed skill draft when the user clicks Save without clicking Add first', async () => {
    const user = userEvent.setup()
    let capturedBody: unknown = null

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(buildWorkerProfileFixture({ skills: [] })),
      ),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBody = await request.json()
        return HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [{ id: 2, name: 'House Wiring', subcategory: 'Electrical' }],
          }),
        )
      }),
    )

    renderWithProviders(<WorkerProfile />)

    const skillInput = await screen.findByLabelText('Your skills')
    await user.type(skillInput, 'ghar wiring')

    const skillsForm = skillInput.closest('form') as HTMLFormElement
    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(capturedBody).toEqual({ skill_input: ['ghar wiring'], skill_ids: [] })
    })
    expect(await screen.findByText('Selected standardized skills')).toBeInTheDocument()
    expect(screen.getAllByText('House Wiring').length).toBeGreaterThan(0)
  })

  it('explains a fuzzy skill match and lets the worker replace it with a similar skill', async () => {
    const user = userEvent.setup()
    const capturedBodies: unknown[] = []

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(buildWorkerProfileFixture({ skills: [] })),
      ),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBodies.push(await request.json())

        if (capturedBodies.length === 1) {
          return HttpResponse.json(
            buildWorkerProfileFixture({
              skills: [{ id: 8, name: 'Electrical Panel Wiring', subcategory: 'Electrical' }],
              skill_matches: [
                {
                  input_term: 'sarkit wiring',
                  method: 'fuzzy',
                  confidence: 85.5,
                  matched_skill_was_selected: false,
                  matched_skill: {
                    id: 8,
                    name: 'Electrical Panel Wiring',
                    subcategory: 'Electrical',
                  },
                  suggestions: [
                    {
                      id: 8,
                      name: 'Electrical Panel Wiring',
                      subcategory: 'Electrical',
                      confidence: 85.5,
                    },
                    { id: 2, name: 'House Wiring', subcategory: 'Electrical', confidence: 75 },
                  ],
                },
              ],
            }),
          )
        }

        return HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [{ id: 2, name: 'House Wiring', subcategory: 'Electrical' }],
          }),
        )
      }),
    )

    renderWithProviders(<WorkerProfile />)

    const input = await screen.findByLabelText('Your skills')
    await user.type(input, 'sarkit wiring')
    const skillsForm = input.closest('form') as HTMLFormElement
    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))

    const review = await screen.findByRole('region', { name: 'Review match for sarkit wiring' })
    expect(review).toHaveTextContent(
      '“sarkit wiring” was matched to Electrical Panel Wiring (86% match).',
    )

    await user.click(within(review).getByRole('button', { name: 'House Wiring (75%)' }))
    expect(screen.getByText('House Wiring selected. Save this section to apply the change.')).toBeInTheDocument()
    expect(within(skillsForm).queryByText('Saved')).not.toBeInTheDocument()

    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))
    await waitFor(() => {
      expect(capturedBodies).toEqual([
        { skill_input: ['sarkit wiring'], skill_ids: [] },
        { skill_input: [], skill_ids: [2] },
      ])
    })
  })

  it('lets the worker remove an automatic match and send the original phrase for review', async () => {
    const user = userEvent.setup()
    const capturedBodies: unknown[] = []

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(buildWorkerProfileFixture({ skills: [] })),
      ),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBodies.push(await request.json())

        if (capturedBodies.length === 1) {
          return HttpResponse.json(
            buildWorkerProfileFixture({
              skills: [{ id: 8, name: 'Electrical Panel Wiring', subcategory: 'Electrical' }],
              skill_matches: [
                {
                  input_term: 'sarkit wiring',
                  method: 'fuzzy',
                  confidence: 85.5,
                  matched_skill_was_selected: false,
                  matched_skill: {
                    id: 8,
                    name: 'Electrical Panel Wiring',
                    subcategory: 'Electrical',
                  },
                  suggestions: [],
                },
              ],
            }),
          )
        }

        return HttpResponse.json(
          buildWorkerProfileFixture({ skills: [], unmatched_terms: ['sarkit wiring'] }),
        )
      }),
    )

    renderWithProviders(<WorkerProfile />)

    const input = await screen.findByLabelText('Your skills')
    await user.type(input, 'sarkit wiring')
    const skillsForm = input.closest('form') as HTMLFormElement
    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))

    const reviewButton = await screen.findByRole('button', {
      name: 'Not the job I was looking for',
    })
    await user.click(reviewButton)
    const queuedReview = screen.getByRole('status', {
      name: 'Skill reviews waiting to be saved',
    })
    expect(queuedReview).toHaveTextContent('“sarkit wiring” will be sent when you save')
    expect(within(queuedReview).getByRole('button', { name: 'Cancel review for sarkit wiring' }))
      .toBeInTheDocument()

    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))
    await waitFor(() => {
      expect(capturedBodies[1]).toEqual({
        skill_input: [],
        skill_ids: [],
        skill_review_input: ['sarkit wiring'],
      })
    })
    expect(await screen.findByText('Review request recorded')).toBeInTheDocument()
    expect(screen.queryByText(/we couldn't confidently match/i)).not.toBeInTheDocument()
  })

  it('retains an existing skill when a disputed phrase matched that same skill', async () => {
    const user = userEvent.setup()
    const capturedBodies: unknown[] = []
    const panelSkill = { id: 8, name: 'Electrical Panel Wiring', subcategory: 'Electrical' }

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(buildWorkerProfileFixture({ skills: [panelSkill] })),
      ),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBodies.push(await request.json())

        if (capturedBodies.length === 1) {
          return HttpResponse.json(
            buildWorkerProfileFixture({
              skills: [panelSkill],
              skill_matches: [
                {
                  input_term: 'sarkit wiring',
                  method: 'fuzzy',
                  confidence: 85.5,
                  matched_skill_was_selected: true,
                  matched_skill: panelSkill,
                  suggestions: [],
                },
              ],
            }),
          )
        }

        return HttpResponse.json(
          buildWorkerProfileFixture({ skills: [panelSkill], unmatched_terms: ['sarkit wiring'] }),
        )
      }),
    )

    renderWithProviders(<WorkerProfile />)

    const input = await screen.findByLabelText('Your skills')
    await user.type(input, 'sarkit wiring')
    await user.click(screen.getByRole('button', { name: 'Add' }))
    const skillsForm = input.closest('form') as HTMLFormElement
    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))
    await user.click(
      await screen.findByRole('button', {
        name: 'Not the job I was looking for',
      }),
    )
    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(capturedBodies[1]).toEqual({
        skill_input: [],
        skill_ids: [8],
        skill_review_input: ['sarkit wiring'],
      })
    })
  })

  it('retains a shared skill when an exact phrase protects a disputed fuzzy match', async () => {
    const user = userEvent.setup()
    let capturedBody: unknown = null
    const panelSkill = { id: 8, name: 'Electrical Panel Wiring', subcategory: 'Electrical' }

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [panelSkill],
            skill_matches: [
              {
                input_term: 'Electrical Panel Wiring',
                method: 'exact_name',
                confidence: 100,
                matched_skill_was_selected: false,
                matched_skill: panelSkill,
                suggestions: [],
              },
              {
                input_term: 'sarkit wiring',
                method: 'fuzzy',
                confidence: 85.5,
                matched_skill_was_selected: false,
                matched_skill: panelSkill,
                suggestions: [],
              },
            ],
          }),
        ),
      ),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBody = await request.json()
        return HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [panelSkill],
            unmatched_terms: ['sarkit wiring'],
          }),
        )
      }),
    )

    renderWithProviders(<WorkerProfile />)

    await user.click(
      await screen.findByRole('button', {
        name: 'Not the job I was looking for',
      }),
    )
    const skillsForm = screen.getByLabelText('Your skills').closest('form') as HTMLFormElement
    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(capturedBody).toEqual({
        skill_input: [],
        skill_ids: [8],
        skill_review_input: ['sarkit wiring'],
      })
    })
  })

  it('lets the worker choose a standardized skill by category', async () => {
    const user = userEvent.setup()
    let capturedBody: unknown = null

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(buildWorkerProfileFixture({ skills: [] })),
      ),
      http.get(`${API_ROOT}/taxonomy/tree/`, () => HttpResponse.json(CATEGORY_TREE_FIXTURES)),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBody = await request.json()
        return HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [{ id: 2, name: 'House Wiring', subcategory: 'Electrical' }],
          }),
        )
      }),
    )

    renderWithProviders(<WorkerProfile />)

    const manualToggle = await screen.findByRole('button', { name: 'Choose a skill manually' })
    expect(manualToggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(manualToggle)
    expect(manualToggle).toHaveAttribute('aria-expanded', 'true')
    await user.selectOptions(await screen.findByLabelText('Category'), '1')
    await user.selectOptions(screen.getByLabelText('Subcategory'), '1')
    await user.selectOptions(screen.getByLabelText('Skill'), '2')
    await user.click(screen.getByRole('button', { name: 'Select skill' }))

    expect(
      screen.getByText('House Wiring selected. Save this section to apply the change.'),
    ).toBeInTheDocument()

    const input = screen.getByLabelText('Your skills')
    const skillsForm = input.closest('form') as HTMLFormElement
    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))
    await waitFor(() => {
      expect(capturedBody).toEqual({ skill_input: [], skill_ids: [2] })
    })
  })

  it('lets the worker keep an automatic match as an explicit selected skill', async () => {
    const user = userEvent.setup()
    let capturedBody: unknown = null
    const panelSkill = { id: 8, name: 'Electrical Panel Wiring', subcategory: 'Electrical' }

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [panelSkill],
            skill_matches: [
              {
                input_term: 'sarkit wiring',
                method: 'fuzzy',
                confidence: 85.5,
                matched_skill_was_selected: false,
                matched_skill: panelSkill,
                suggestions: [],
              },
            ],
          }),
        ),
      ),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBody = await request.json()
        return HttpResponse.json(buildWorkerProfileFixture({ skills: [panelSkill] }))
      }),
    )

    renderWithProviders(<WorkerProfile />)

    const stableDecisionButton = await screen.findByRole('button', {
      name: 'Choose a skill manually',
    })
    const review = await screen.findByRole('region', { name: 'Review match for sarkit wiring' })
    await user.click(within(review).getByRole('button', { name: 'Keep this match' }))

    expect(screen.queryByRole('region', { name: 'Review match for sarkit wiring' }))
      .not.toBeInTheDocument()
    // Scoped to the Skills form: other sections have a status of their own.
    const skillsStatusForm = screen.getByLabelText('Your skills').closest('form') as HTMLFormElement
    expect(within(skillsStatusForm).getByRole('status')).toHaveTextContent(
      'Automatic match kept: Electrical Panel Wiring.',
    )
    expect(stableDecisionButton).toHaveFocus()
    const selectedList = screen.getByRole('list', { name: 'Selected standardized skills' })
    expect(within(selectedList).getByText('Electrical Panel Wiring')).toBeInTheDocument()

    const skillsForm = screen.getByLabelText('Your skills').closest('form') as HTMLFormElement
    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))
    await waitFor(() => {
      expect(capturedBody).toEqual({ skill_input: [], skill_ids: [8] })
    })
  })

  it('restores the automatic match when a queued review is cancelled', async () => {
    const user = userEvent.setup()
    let capturedBody: unknown = null
    const panelSkill = { id: 8, name: 'Electrical Panel Wiring', subcategory: 'Electrical' }

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [panelSkill],
            skill_matches: [
              {
                input_term: 'sarkit wiring',
                method: 'fuzzy',
                confidence: 85.5,
                matched_skill_was_selected: false,
                matched_skill: panelSkill,
                suggestions: [],
              },
            ],
          }),
        ),
      ),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBody = await request.json()
        return HttpResponse.json(buildWorkerProfileFixture({ skills: [panelSkill] }))
      }),
    )

    renderWithProviders(<WorkerProfile />)

    await user.click(
      await screen.findByRole('button', {
        name: 'Not the job I was looking for',
      }),
    )
    const queuedReview = screen.getByRole('status', {
      name: 'Skill reviews waiting to be saved',
    })
    await user.click(
      within(queuedReview).getByRole('button', { name: 'Cancel review for sarkit wiring' }),
    )

    expect(screen.queryByRole('status', { name: 'Skill reviews waiting to be saved' }))
      .not.toBeInTheDocument()
    expect(screen.getByText(/review request for “sarkit wiring” cancelled/i)).toBeInTheDocument()

    const skillsForm = screen.getByLabelText('Your skills').closest('form') as HTMLFormElement
    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))
    await waitFor(() => {
      expect(capturedBody).toEqual({ skill_input: [], skill_ids: [8] })
    })
  })

  it('preserves an unresolved automatic match while saving another raw phrase', async () => {
    const user = userEvent.setup()
    let capturedBody: unknown = null
    const panelSkill = { id: 8, name: 'Electrical Panel Wiring', subcategory: 'Electrical' }
    const unresolvedMatch = {
      input_term: 'sarkit wiring',
      method: 'fuzzy' as const,
      confidence: 85.5,
      matched_skill_was_selected: false,
      matched_skill: panelSkill,
      suggestions: [],
    }

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [panelSkill],
            skill_matches: [unresolvedMatch],
          }),
        ),
      ),
      http.patch(`${API_ROOT}/profiles/worker/me/`, async ({ request }) => {
        capturedBody = await request.json()
        return HttpResponse.json(
          buildWorkerProfileFixture({
            skills: [panelSkill],
            skill_matches: [unresolvedMatch],
          }),
        )
      }),
    )

    renderWithProviders(<WorkerProfile />)

    expect(
      await screen.findByRole('region', { name: 'Review match for sarkit wiring' }),
    ).toBeInTheDocument()
    const input = screen.getByLabelText('Your skills')
    await user.type(input, 'tile laying')
    const skillsForm = input.closest('form') as HTMLFormElement
    await user.click(within(skillsForm).getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(capturedBody).toEqual({
        skill_input: ['sarkit wiring', 'tile laying'],
        skill_ids: [],
      })
    })
    expect(
      screen.getByRole('region', { name: 'Review match for sarkit wiring' }),
    ).toBeInTheDocument()
  })

  it('does not block the form when geolocation permission is denied', async () => {
    const user = userEvent.setup()
    const getCurrentPosition = vi.fn((_success, error) => {
      error({ code: 1, PERMISSION_DENIED: 1 })
    })
    vi.stubGlobal('navigator', { ...navigator, geolocation: { getCurrentPosition } })

    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture())),
    )

    renderWithProviders(<WorkerProfile />)

    await user.click(await screen.findByRole('button', { name: 'Open map and place search' }))
    expect(getCurrentPosition).not.toHaveBeenCalled()
    await user.click(await screen.findByRole('button', { name: 'Use my current location' }))

    expect(await screen.findByText(/location permission was denied/i)).toBeInTheDocument()

    // The rest of the form remains fully usable.
    expect(screen.getByLabelText('Search an area, landmark or address')).not.toBeDisabled()
  })

  it('shows an API error state when the profile fails to load, with a retry action', async () => {
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json({ detail: 'Server error' }, { status: 500 }),
      ),
    )

    renderWithProviders(<WorkerProfile />)

    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('has no automatically-detectable accessibility violations', async () => {
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture())),
    )

    const { container } = renderWithProviders(<WorkerProfile />)
    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: 'Save' }).length).toBeGreaterThan(0)
    })

    const results = await axe(container)
    expect(results).toHaveNoViolations()
  })
})
