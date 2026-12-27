import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18next from '@/i18n'
import { WorkerOpportunities } from '@/pages/worker/Opportunities'
import { WorkerProfile } from '@/pages/worker/Profile'
import { buildMissingSkillAdvisoryFixture, buildOpportunityAdvisoryFixture, buildWorkerProfileFixture } from '@/test/fixtures'
import { API_ROOT } from '@/test/msw/handlers'
import { server } from '@/test/msw/server'
import { renderWithProviders, resetAuthStore, setAuthenticatedUser } from '@/test/utils'
import type { SkillMatch } from '@/types/profile'
import type { JobTaxonomyMatchedTerm } from '@/types/taxonomy'
import { JobSkillInferenceResults } from './JobSkillInferenceResults'
import { MissingSkillRow } from './MissingSkillRow'
import { SkillMatchReview } from './SkillMatchReview'

/** Administrators can type anything into a name. It is text, never markup. */
const HOSTILE = [
  'नेपाली<br/>नाम',
  'नेपाली</skill><skill style="color:red">नाम',
  'नेपाली<skill/><name/><strong>नाम</strong>',
  'नेपाली {{percent}} $t(common.retry) &lt;b&gt; नाम',
]

const SKILL = { id: 6, name: 'Tile Installation', category: 'Construction', subcategory: 'Masonry' }
const named = (name_ne: string) => ({ ...SKILL, name_ne, category_ne: name_ne, subcategory_ne: name_ne })

const missingSkill = (name_ne: string) => (
  <MissingSkillRow advisory={buildMissingSkillAdvisoryFixture({ skill: named(name_ne), missing_frequency: 2, job_ids: [] })} jobTitleById={new Map()} />
)

const match = (name_ne: string): SkillMatch => ({
  input_term: 'tiles', matched_skill: named(name_ne), confidence: 80, method: 'fuzzy', suggestions: [],
} as unknown as SkillMatch)
const review = (name_ne: string) => (
  <SkillMatchReview match={match(name_ne)} onAccept={vi.fn()} onChoose={vi.fn()} onRequestReview={vi.fn()} reviewLabel="Review" />
)

const inference = (name_ne: string) => (
  <JobSkillInferenceResults
    matches={[{
      term: 'Tile Installation', source: 'required_skill', skill_id: 6, skill_name: SKILL.name, skill_name_ne: name_ne,
      category: 1, category_name: 'Construction', category_name_ne: name_ne,
      subcategory: 2, subcategory_name: 'Masonry', subcategory_name_ne: name_ne,
      confidence: 80, method: 'fuzzy', suggestions: [], is_confident_match: true,
    } as unknown as JobTaxonomyMatchedTerm]}
    selectedSubcategoryId={null}
    termLabel={() => i18next.language === 'ne' ? name_ne : 'Tile Installation'}
  />
)

/** Tags and attributes, without the text. */
const structure = (container: HTMLElement) =>
  [...container.querySelectorAll('*')].map((element) =>
    [element.tagName, ...[...element.attributes].filter(({ name }) => name !== 'id' && name !== 'aria-controls').map(({ name, value }) => `${name}=${value}`)].join(' '))

beforeEach(() => {
  resetAuthStore()
  vi.spyOn(console, 'error')
})
afterEach(() => vi.mocked(console.error).mockRestore())

describe.each([
  ['MissingSkillRow', missingSkill, 1],
  ['SkillMatchReview', review, 1],
  // Summary, term, skill, category and subcategory.
  ['JobSkillInferenceResults', inference, 5],
])('%s', (_, build, times) => {
  it.each(HOSTILE)('shows the name %s literally', async (name) => {
    await i18next.changeLanguage('ne')
    const ordinary = renderWithProviders(build('टायल लगाउने'))
    const expected = { text: ordinary.container.textContent!, structure: structure(ordinary.container) }
    ordinary.unmount()

    const { container } = renderWithProviders(build(name))
    expect(container.textContent!.split(name)).toHaveLength(times + 1)
    // The same sentence and elements as with an ordinary name.
    expect(container.textContent).toBe(expected.text.replaceAll('टायल लगाउने', name))
    expect(structure(container)).toEqual(expected.structure)
    expect(console.error).not.toHaveBeenCalled()
  })
})

describe('MissingSkillRow labels', () => {
  it.each([
    ['ne', 'टायल लगाउने', 'टायल लगाउने — हाम्रो अनुमानमा तपाईंलाई मिल्न नजिक रहेका 2 वटा कामका लागि चाहिने सीप।', 'ne'],
    ['ne', '', 'Tile Installation — हाम्रो अनुमानमा तपाईंलाई मिल्न नजिक रहेका 2 वटा कामका लागि चाहिने सीप।', 'en'],
    ['en', 'टायल लगाउने', 'Tile Installation — a required skill for 2 jobs that came close in our match estimate.', 'en'],
  ])('in %s with the Nepali name "%s"', async (language, name_ne, sentence, lang) => {
    await i18next.changeLanguage(language)
    const { container } = renderWithProviders(missingSkill(name_ne))
    expect(container.textContent).toBe(sentence)
    const label = screen.getByText(sentence.split(' — ')[0])
    expect(label).toHaveAttribute('lang', lang)
    expect(label).toHaveClass('font-semibold')
  })
})

describe('on the page', () => {
  const user = { id: 1, username: 'w', email: 'w@example.com', phone_number: '9811100011', role: 'WORKER' as const, is_contact_verified: true }

  it.each(HOSTILE)('the advisory keeps %s, its state and its data when the language changes', async (name) => {
    let requests = 0
    const count = () => { requests += 1 }
    server.events.on('request:start', count)
    server.use(
      http.get(`${API_ROOT}/recommendations/opportunities/`, () =>
        HttpResponse.json({ ...buildOpportunityAdvisoryFixture(), missing_skills: [buildMissingSkillAdvisoryFixture({ skill: named(name) })] })),
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture())),
    )
    setAuthenticatedUser(user)
    const { container } = renderWithProviders(<WorkerOpportunities />)
    const toggle = (await screen.findAllByRole('button', { name: 'Why this match?' }))[0]
    await userEvent.click(toggle)
    expect(container).toHaveTextContent('Tile Installation — a required skill for')
    await act(() => new Promise((resolve) => setTimeout(resolve, 100)))
    const before = requests

    await act(() => i18next.changeLanguage('ne'))
    expect(screen.getByText(name)).toHaveAttribute('lang', 'ne')
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await act(() => i18next.changeLanguage('en'))
    expect(container).toHaveTextContent('Tile Installation — a required skill for')
    await act(() => new Promise((resolve) => setTimeout(resolve, 100)))
    expect(requests).toBe(before)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(console.error).not.toHaveBeenCalled()
    server.events.removeListener('request:start', count)
  })

  it.each(HOSTILE)('the profile explains a match with %s', async (name) => {
    const skill = named(name)
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture({ skills: [skill] }))),
      http.patch(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json({ ...buildWorkerProfileFixture({ skills: [skill] }), skill_matches: [{ ...match(name), method: 'exact_alias', confidence: 100 }] })),
      // Asked for 350 ms after a skill is typed, so only if saving takes longer than that.
      http.post(`${API_ROOT}/taxonomy/infer-job-category/`, () =>
        HttpResponse.json({
          category: null, category_name: null, subcategory: null, subcategory_name: null,
          matched_terms: [], suggested_terms: [], confidence: 0,
        })),
    )
    setAuthenticatedUser(user)
    const { container } = renderWithProviders(<WorkerProfile />)
    await userEvent.type(await screen.findByLabelText('Your skills'), 'tiles{Enter}')
    await userEvent.click(screen.getByLabelText('Your skills').closest('form')!.querySelector('button[type="submit"]')!)
    await waitFor(() => expect(container.querySelector('[aria-controls="skill-match-details-6"]')).not.toBeNull())
    await act(() => i18next.changeLanguage('ne'))
    if (!container.querySelector('#skill-match-details-6')) await userEvent.click(container.querySelector('[aria-controls="skill-match-details-6"]')!)
    const [sentence] = container.querySelectorAll('#skill-match-details-6 p')
    expect(sentence).toHaveTextContent(`“tiles” लाई ${name} सँग मिलाइयो, 100% मिल्छ।`)
    expect([...sentence.children].map((element) => [element.tagName, element.textContent])).toEqual([['STRONG', name], ['STRONG', '100% मिल्छ']])
    expect(console.error).not.toHaveBeenCalled()
  })
})
