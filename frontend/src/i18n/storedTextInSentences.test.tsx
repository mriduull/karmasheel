import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18next from '@/i18n'
import { CloseJobConfirmDialog } from '@/components/shared/CloseJobConfirmDialog'
import { SkillMatchReview } from '@/components/shared/SkillMatchReview'
import { WithdrawConfirmDialog } from '@/components/shared/WithdrawConfirmDialog'
import { EmployerDashboard } from '@/pages/employer/Dashboard'
import { Register } from '@/pages/public/Register'
import { WorkerDashboard } from '@/pages/worker/Dashboard'
import { WorkerProfile } from '@/pages/worker/Profile'
import { buildApplicationFixture, buildEmployerJobFixture, buildEmployerProfileFixture, buildWorkerProfileFixture } from '@/test/fixtures'
import { API_ROOT } from '@/test/msw/handlers'
import { server } from '@/test/msw/server'
import { renderWithProviders, resetAuthStore, setAuthenticatedUser } from '@/test/utils'
import type { SkillMatch } from '@/types/profile'

/** Titles, names and typed phrases come from people. In a sentence they are text, never markup. */
const ORDINARY = ['House wiring', 'घरको तार जडान']
const MARKUP = [
  'Wiring<br/>work',
  '<strong>Wiring</strong> &lt;b&gt; {{percent}}',
  'x</job></name></term></skill>y<job><name><term><skill>z',
  // Used to throw: React rejects a style that is text.
  'x</job><job style="color:red">y',
  'x</name><name style="color:red">y',
  'x<skill style="color:red">y</skill>',
]
const TEXTS = [...ORDINARY, ...MARKUP]
const languageOf = (text: string) => (/[ऀ-ॿ]/.test(text) ? 'ne' : 'en')

const USER = { id: 1, username: 'demo', email: 'w@example.com', phone_number: '9811100011', role: 'WORKER' as const, is_contact_verified: true }
const switchTo = (language: 'en' | 'ne') => act(() => i18next.changeLanguage(language))

/** The sentence's text, and its child elements as [tag, attributes, text]. */
const sentence = (element: Element) => ({
  text: element.textContent,
  elements: [...element.querySelectorAll('*')].map((child) => [
    child.tagName.toLowerCase(),
    Object.fromEntries([...child.attributes].map(({ name, value }) => [name, value])),
    child.textContent,
  ]),
})

beforeEach(() => {
  resetAuthStore()
  localStorage.clear()
  vi.spyOn(console, 'error')
})
afterEach(() => {
  expect(console.error).not.toHaveBeenCalled()
  vi.mocked(console.error).mockRestore()
})

describe.each([
  {
    dialog: 'withdraw',
    build: (title: string, props: DialogProps) => <WithdrawConfirmDialog application={buildApplicationFixture({ job_title: title })} {...props} />,
    en: (title: string) => `You're about to withdraw your application for ${title}. This can't be undone, and you won't be able to apply to this job again from this account.`,
    ne: (title: string) => `तपाईं ${title} को आवेदन फिर्ता लिँदै हुनुहुन्छ। यो फेरि बदल्न मिल्दैन, र यो खाताबाट यही काममा फेरि आवेदन दिन पनि मिल्दैन।`,
    keys: 'applications.withdrawDialog' as const,
  },
  {
    dialog: 'close job',
    build: (title: string, props: DialogProps) => <CloseJobConfirmDialog job={buildEmployerJobFixture({ title })} {...props} />,
    en: (title: string) => `You're about to close ${title}. New applications will stop immediately, and this can't be undone — a closed job can't be reopened.`,
    ne: (title: string) => `तपाईं ${title} बन्द गर्दै हुनुहुन्छ। त्यसपछि नयाँ आवेदन आउँदैन। बन्द गरेको काम फेरि खोल्न मिल्दैन।`,
    keys: 'jobs.closeDialog' as const,
  },
])('$dialog dialog', ({ build, en, ne, keys }) => {
  it.each(TEXTS)('shows the title %s, stays open in both languages, and confirms and cancels', async (title) => {
    const props = { isSubmitting: false, error: 'Could not save.', onConfirm: vi.fn(), onCancel: vi.fn() }
    renderWithProviders(build(title, props))
    const dialog = screen.getByRole('alertdialog')
    const description = dialog.querySelector('h2')!.nextElementSibling!
    const elements = [['strong', { class: 'text-text-primary', lang: languageOf(title) }, title]]
    expect(sentence(description)).toEqual({ text: en(title), elements })

    await switchTo('ne')
    expect(screen.getByRole('alertdialog')).toBe(dialog)
    expect(sentence(description)).toEqual({ text: ne(title), elements })
    expect(dialog).toHaveTextContent('Could not save.')

    await userEvent.click(screen.getByRole('button', { name: i18next.t(`${keys}.confirm`) }))
    expect(props.onConfirm).toHaveBeenCalledTimes(1)
    expect(props.onCancel).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: i18next.t(`${keys}.cancel`) }))
    expect(props.onCancel).toHaveBeenCalledTimes(1)
    expect(props.onConfirm).toHaveBeenCalledTimes(1)
  })
})

interface DialogProps {
  isSubmitting: boolean
  error: string
  onConfirm: () => void
  onCancel: () => void
}

describe('names', () => {
  it.each(TEXTS)('the registration page greets %s', async (name) => {
    server.use(http.post(`${API_ROOT}/auth/register/`, () => HttpResponse.json({ ...USER, full_name: name, display_name: name }, { status: 201 })))
    renderWithProviders(<Register />)
    await userEvent.click(screen.getByLabelText('Full name'))
    await userEvent.paste('Test Person')
    await userEvent.type(screen.getByLabelText('Phone number'), '9811100011')
    await userEvent.type(screen.getByLabelText('Password'), 'Str0ng-pass-x')
    await userEvent.click(document.querySelector('button[type="submit"]')!)

    const greeting = (await screen.findByText(/your account is ready/)).closest('p')!
    const elements = [['strong', { class: 'text-text-primary' }, name]]
    expect(sentence(greeting)).toEqual({ text: `Welcome, ${name} — your account is ready. Log in to set up your profile next.`, elements })
    await switchTo('ne')
    expect(sentence(greeting)).toEqual({ text: `स्वागत छ, ${name} — तपाईंको खाता तयार छ। अब आफ्नो प्रोफाइल बनाउन लग इन गर्नुहोस्।`, elements })
  })

  it.each(TEXTS)('both dashboards greet %s', async (name) => {
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture())),
      http.get(`${API_ROOT}/profiles/employer/me/`, () => HttpResponse.json(buildEmployerProfileFixture({ organization_name: '' }))),
      http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
      http.get(`${API_ROOT}/jobs/`, () => HttpResponse.json([])),
    )
    const elements = [['span', { class: 'break-all' }, name]]
    for (const [role, Page] of [['WORKER', WorkerDashboard], ['EMPLOYER', EmployerDashboard]] as const) {
      await switchTo('en')
      setAuthenticatedUser({ ...USER, role, display_name: name })
      const { unmount } = renderWithProviders(<Page />)
      const heading = screen.getByRole('heading', { level: 1 })
      expect(sentence(heading)).toEqual({ text: `Welcome, ${name}`, elements })
      await switchTo('ne')
      expect(sentence(heading)).toEqual({ text: `नमस्ते, ${name}`, elements })
      unmount()
    }
  })
})

describe('typed skill phrases', () => {
  const skill = { id: 6, name: 'Tile Installation', category: 'Construction', subcategory: 'Masonry' }
  const buildMatch = (term: string, method: SkillMatch['method']): SkillMatch => ({
    input_term: term, method, confidence: 80, matched_skill: skill, matched_skill_was_selected: true, suggestions: [],
  })

  it.each(TEXTS)('the match review quotes %s', async (term) => {
    for (const [method, en, ne] of [
      ['exact_alias', '', ''],
      ['fuzzy', ' (80% match)', ' (80% मिल्छ)'],
    ] as const) {
      await switchTo('en')
      const { container, unmount } = renderWithProviders(
        <SkillMatchReview match={buildMatch(term, method)} onAccept={vi.fn()} onChoose={vi.fn()} onRequestReview={vi.fn()} reviewLabel="Review" />,
      )
      const line = container.querySelector('h3 + p')!
      const elements = [['strong', { lang: 'en' }, 'Tile Installation']]
      expect(sentence(line)).toEqual({ text: `“${term}” was matched to Tile Installation${en}.`, elements })
      await switchTo('ne')
      expect(sentence(line)).toEqual({ text: `“${term}” लाई Tile Installation सँग मिलाइयो${ne}।`, elements })
      unmount()
    }
  })

  it.each(TEXTS)('the profile quotes %s and stays expanded', async (term) => {
    const profile = buildWorkerProfileFixture({ skills: [skill] })
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(profile)),
      http.patch(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json({ ...profile, skill_matches: [buildMatch(term, 'exact_alias')] })),
    )
    setAuthenticatedUser(USER)
    const { container } = renderWithProviders(<WorkerProfile />)
    const input = await screen.findByLabelText('Your skills')
    await userEvent.type(input, 'tiles{Enter}')
    await userEvent.click(input.closest('form')!.querySelector('button[type="submit"]')!)
    const toggle = await waitFor(() => {
      const button = container.querySelector('[aria-controls="skill-match-details-6"]')
      expect(button).not.toBeNull()
      return button!
    })
    if (toggle.getAttribute('aria-expanded') !== 'true') await userEvent.click(toggle)

    const line = container.querySelector('#skill-match-details-6 p')!
    expect(sentence(line)).toEqual({
      text: `“${term}” matched to Tile Installation with a 80% score.`,
      elements: [['strong', { lang: 'en' }, 'Tile Installation'], ['strong', {}, '80% score']],
    })
    await switchTo('ne')
    expect(sentence(line)).toEqual({
      text: `“${term}” लाई Tile Installation सँग मिलाइयो, 80% मिल्छ।`,
      elements: [['strong', { lang: 'en' }, 'Tile Installation'], ['strong', {}, '80% मिल्छ']],
    })
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
  })
})
