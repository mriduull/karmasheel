import { beforeEach, describe, expect, it, vi } from 'vitest'
import { delay, http, HttpResponse } from 'msw'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import i18next from '@/i18n'
import { tokenStorage } from '@/api/tokenStorage'
import { routeConfig } from '@/routes/router'
import { buildJobFixture, buildWorkerProfileFixture } from '@/test/fixtures'
import { API_ROOT } from '@/test/msw/handlers'
import { server } from '@/test/msw/server'
import {
  createTestQueryClient,
  mockWindowLocationAssign,
  resetAuthStore,
} from '@/test/utils'

const LANGUAGE_KEY = 'workforce-match.language'

function renderAt(path: string) {
  const router = createMemoryRouter(routeConfig, { initialEntries: [path] })
  const view = render(
    <QueryClientProvider client={createTestQueryClient()}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return { ...view, router }
}

const nepali = () => screen.getByRole('button', { name: 'NP – नेपाली' })
const english = () => screen.getByRole('button', { name: 'EN – English' })

beforeEach(() => {
  resetAuthStore()
  server.use(
    http.get(`${API_ROOT}/taxonomy/tree/`, () =>
      HttpResponse.json([{ id: 1, name: 'Construction & Repair', subcategories: [] }]),
    ),
    http.get(`${API_ROOT}/taxonomy/categories/`, () => HttpResponse.json([])),
    http.get(`${API_ROOT}/jobs/browse/`, () => HttpResponse.json([buildJobFixture()])),
    http.get(`${API_ROOT}/profiles/worker/me/`, () =>
      HttpResponse.json(buildWorkerProfileFixture()),
    ),
    http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
  )
})

describe('language switch', () => {
  it('starts in English, whatever the browser prefers', () => {
    vi.spyOn(navigator, 'language', 'get').mockReturnValue('ne-NP')
    renderAt('/login')

    expect(document.documentElement).toHaveAttribute('lang', 'en')
    expect(english()).toHaveAttribute('aria-pressed', 'true')
    expect(nepali()).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('heading', { name: 'Log In' })).toBeInTheDocument()
    vi.restoreAllMocks()
  })

  it('changes the open page both ways, the document language and the saved choice', async () => {
    const user = userEvent.setup()
    renderAt('/login')

    await user.click(nepali())
    expect(screen.getByRole('heading', { name: 'लग इन' })).toBeInTheDocument()
    expect(within(screen.getByRole('navigation', { name: 'मुख्य मेनु' })).getAllByText('खाता खोल्नुहोस्')[0]).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'पासवर्ड देखाउनुहोस्' })).toBeInTheDocument()
    expect(document.documentElement).toHaveAttribute('lang', 'ne')
    expect(localStorage.getItem(LANGUAGE_KEY)).toBe('ne')
    expect(document.title).toBe('कर्मशील')
    expect(screen.getByRole('link', { name: 'कर्मशील' })).toBeInTheDocument()

    await user.click(english())
    expect(screen.getByRole('heading', { name: 'Log In' })).toBeInTheDocument()
    expect(document.documentElement).toHaveAttribute('lang', 'en')
    expect(localStorage.getItem(LANGUAGE_KEY)).toBe('en')
    expect(document.title).toBe('Karmasheel')
    expect(screen.getByRole('link', { name: 'Karmasheel' })).toBeInTheDocument()
  })

  it('works from the keyboard', async () => {
    const user = userEvent.setup()
    renderAt('/login')
    nepali().focus()
    await user.keyboard('{Enter}')
    expect(nepali()).toHaveAttribute('aria-pressed', 'true')
    expect(nepali()).toHaveFocus()
  })

  it.each([
    ['ne', 'ne'],
    ['fr', 'en'],
  ])('starts the app with saved language %s as %s', async (saved, expected) => {
    localStorage.setItem(LANGUAGE_KEY, saved)
    vi.resetModules()
    const fresh = (await import('@/i18n')).default
    expect(fresh.language).toBe(expected)
    expect(document.documentElement).toHaveAttribute('lang', expected)
  })

  it('keeps working when the browser blocks storage', async () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('blocked', 'SecurityError')
    })
    const user = userEvent.setup()
    renderAt('/login')
    await user.click(nepali())
    expect(screen.getByRole('heading', { name: 'लग इन' })).toBeInTheDocument()
    vi.restoreAllMocks()
  })

  it.each(['/', '/login', '/register'])('has no accessibility violations in Nepali at %s', async (path) => {
    await i18next.changeLanguage('ne')
    const { container } = renderAt(path)
    expect(await axe(container)).toHaveNoViolations()
  })
})

describe('forms', () => {
  it('keeps typed values and translates validation messages already shown', async () => {
    const user = userEvent.setup()
    renderAt('/register?role=EMPLOYER')
    await user.type(screen.getByLabelText('Full name'), 'Ram Thapa')
    await user.type(screen.getByLabelText('Phone number'), '98')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByText('Phone number must contain exactly 10 digits.')).toBeInTheDocument()

    await user.click(nepali())
    expect(screen.getByText('फोन नम्बर ठ्याक्कै १० अङ्कको हुनुपर्छ।')).toBeInTheDocument()
    expect(screen.getByText('पासवर्ड लेख्नुहोस्।')).toBeInTheDocument()
    expect(screen.queryByText(/must contain|is required/)).not.toBeInTheDocument()
    expect(screen.getByLabelText('पूरा नाम')).toHaveValue('Ram Thapa')
    expect(screen.getByLabelText('फोन नम्बर')).toHaveValue('98')
    expect(screen.getByRole('radio', { name: 'रोजगारदाता' })).toBeChecked()
  })

  it('translates every server message on a field, and shows unknown ones as received', async () => {
    server.use(
      http.post(`${API_ROOT}/auth/register/`, () =>
        HttpResponse.json(
          {
            phone_number: ['user with this phone number already exists.'],
            password: ['This password is too common.', 'A rule added later.'],
            localization: [
              { path: ['phone_number', 0], code: 'phone_taken', params: {} },
              { path: ['password', 0], code: 'password_too_common', params: {} },
            ],
          },
          { status: 400 },
        ),
      ),
    )
    const user = userEvent.setup()
    renderAt('/register')
    await user.type(screen.getByLabelText('Full name'), 'Ram Thapa')
    await user.type(screen.getByLabelText('Phone number'), '9811100011')
    await user.type(screen.getByLabelText('Password'), 'password')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByText('This password is too common. A rule added later.')).toBeInTheDocument()

    await user.click(nepali())
    expect(screen.getByText('यो फोन नम्बरबाट पहिले नै खाता खोलिएको छ।')).toBeInTheDocument()
    expect(
      screen.getByText('यो पासवर्ड धेरैले राख्ने खालको छ, अर्को राख्नुहोस्। A rule added later.'),
    ).toBeInTheDocument()
  })

  it('translates an open login error', async () => {
    server.use(http.post(`${API_ROOT}/auth/login/`, () => HttpResponse.json({ detail: 'No' }, { status: 401 })))
    const user = userEvent.setup()
    renderAt('/login')
    await user.type(screen.getByLabelText('Phone number or email'), '9811100011')
    await user.type(screen.getByLabelText('Password'), 'wrong-password')
    await user.click(screen.getByRole('button', { name: 'Log In' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('login details are incorrect')

    await user.click(nepali())
    expect(screen.getByRole('alert')).toHaveTextContent('लग इन विवरण मिलेन।')
    expect(screen.getByLabelText('पासवर्ड')).toHaveValue('wrong-password')
  })
})

describe('signed-in screens', () => {
  it('keeps the language through login and logout', async () => {
    server.use(
      http.post(`${API_ROOT}/auth/login/`, async () => {
        await delay(1)
        return HttpResponse.json({ access: 'access', refresh: 'refresh' })
      }),
    )
    const { assignSpy, restore } = mockWindowLocationAssign()
    const user = userEvent.setup()
    const { router } = renderAt('/login')
    await user.click(nepali())
    await user.type(screen.getByLabelText('फोन नम्बर वा इमेल'), '9811100011')
    await user.type(screen.getByLabelText('पासवर्ड'), 'some-password')
    await user.click(screen.getByRole('button', { name: 'लग इन गर्नुहोस्' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/worker'))
    expect(tokenStorage.getRefreshToken()).toBe('refresh')
    expect(localStorage.getItem(LANGUAGE_KEY)).toBe('ne')
    expect(document.title).toBe('कर्मशील')
    expect(screen.getByRole('link', { name: 'कर्मशील' })).toBeInTheDocument()

    await user.click(await screen.findByRole('button', { name: 'प्रोफाइल मेनु' }))
    expect(nepali()).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByRole('button', { name: 'लग आउट' }))
    await waitFor(() => expect(assignSpy).toHaveBeenCalledWith('/'))
    restore()
    expect(tokenStorage.getRefreshToken()).toBeNull()
    expect(localStorage.getItem(LANGUAGE_KEY)).toBe('ne')
    expect(document.title).toBe('कर्मशील')
    expect(screen.getByRole('link', { name: 'कर्मशील' })).toBeInTheDocument()
  })
})

describe('landing page', () => {
  it('is in Nepali, with job data and category names as stored', async () => {
    renderAt('/')
    await screen.findByText('Construction & Repair')
    await act(() => i18next.changeLanguage('ne'))

    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('आफूलाई मिल्ने काम')
    expect(screen.getAllByText('बानेश्वर, काठमाडौं').length).toBeGreaterThan(0)
    expect(screen.getByText('० किसिमका काम')).toBeInTheDocument()
    expect(await screen.findByText('रु. १,३०० / दिन')).toBeInTheDocument()
    expect(screen.getByText('House Wiring for New Apartment Block')).toHaveAttribute('lang', 'en')
    expect(screen.getByText('Construction & Repair')).toHaveAttribute('lang', 'en')
  })
})
