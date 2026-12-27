import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { act, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import i18next from '@/i18n'
import { nameMatches } from '@/i18n/taxonomy'
import { API_ROOT } from '@/test/msw/handlers'
import { server } from '@/test/msw/server'
import { renderWithProviders } from '@/test/utils'
import type { CategoryTree } from '@/types/taxonomy'
import { ManualSkillPicker } from './ManualSkillPicker'

const TREE: CategoryTree[] = [
  {
    id: 1,
    name: 'Construction & Repair',
    name_ne: 'निर्माण र मर्मत',
    subcategories: [
      {
        id: 11,
        name: 'Electrical',
        name_ne: 'बिजुलीको काम',
        skills: [{ id: 101, name: 'House Wiring', name_ne: 'घरमा बिजुलीको तार जडान' }],
      },
    ],
  },
  {
    id: 2,
    name: 'Domestic & Local Services',
    name_ne: 'घरायसी र स्थानीय सेवा',
    subcategories: [
      {
        id: 21,
        name: 'Cleaning',
        name_ne: 'सरसफाइ',
        skills: [
          { id: 201, name: 'House Cleaning', name_ne: 'घर सफा गर्ने' },
          { id: 202, name: 'Deep Cleaning', name_ne: '' },
        ],
      },
    ],
  },
]
const skill = (id: number, name: string, subcategory: number) => ({ id, name, name_ne: '', subcategory })

let searches: string[]
let answer: () => Response | Promise<Response>

beforeEach(() => {
  searches = []
  answer = () => HttpResponse.json([skill(201, 'House Cleaning', 21)])
  server.use(
    http.get(`${API_ROOT}/taxonomy/tree/`, () => HttpResponse.json(TREE)),
    http.get(`${API_ROOT}/taxonomy/skills/`, ({ request }) => {
      searches.push(new URL(request.url).searchParams.get('search') ?? '')
      return answer()
    }),
  )
})
afterEach(async () => {
  await act(() => i18next.changeLanguage('en'))
})

async function open(onSubmit = vi.fn()) {
  const onSelect = vi.fn()
  const view = renderWithProviders(
    <form onSubmit={(event) => { event.preventDefault(); onSubmit() }}>
      <ManualSkillPicker id="picker" onSelect={onSelect} onCancel={vi.fn()} />
    </form>,
  )
  return { ...view, onSelect, onSubmit, input: await screen.findByRole('searchbox') }
}

describe('ManualSkillPicker search', () => {
  it('selects the canonical skill from a Nepali search', async () => {
    await act(() => i18next.changeLanguage('ne'))
    const { onSelect, input, container } = await open()

    await userEvent.type(input, 'घर सफा')
    const result = await screen.findByRole('button', { name: /^घर सफा गर्ने/ })
    expect(result).toHaveTextContent('घरायसी र स्थानीय सेवा → सरसफाइ')
    expect(searches.at(-1)).toBe('घर सफा')
    expect(await axe(container)).toHaveNoViolations()

    await userEvent.click(result)
    expect(onSelect).toHaveBeenCalledExactlyOnceWith({
      id: 201,
      name: 'House Cleaning',
      name_ne: 'घर सफा गर्ने',
      subcategory: 'Cleaning',
      subcategory_ne: 'सरसफाइ',
      category: 'Domestic & Local Services',
      category_ne: 'घरायसी र स्थानीय सेवा',
    })
  })

  it('shows English names in English, and leaves out skills that are not in the list', async () => {
    answer = () => HttpResponse.json([skill(202, 'Deep Cleaning', 21), skill(999, 'Retired Skill', 21)])
    const { input } = await open()
    await userEvent.type(input, 'gahiro safai')
    expect(await screen.findByRole('button', { name: /^Deep Cleaning/ })).toBeVisible()
    expect(screen.queryByText('Retired Skill')).not.toBeInTheDocument()
  })

  it.each([
    ['en', 'electr', 'Show skills in Electrical'],
    ['en', 'बिजुली', 'Show skills in Electrical'],
    ['ne', 'बिजुली', 'बिजुलीको काम का सीप हेर्नुहोस्'],
  ])('opens a type of work found by either name (%s, %s)', async (language, typed, label) => {
    await act(() => i18next.changeLanguage(language))
    answer = () => HttpResponse.json([])
    const { input } = await open()
    await userEvent.type(input, typed)
    await userEvent.click(await screen.findByRole('button', { name: label }))
    const [category, subcategory, skills] = screen.getAllByRole('combobox')
    expect(category).toHaveValue('1')
    expect(subcategory).toHaveValue('11')
    expect(skills).toHaveFocus()
    expect(within(skills).getAllByRole('option')).toHaveLength(2)
    expect(input).toHaveValue('')
  })

  it('says so when nothing is found, and never submits the form around it', async () => {
    answer = () => HttpResponse.json([])
    const { input, onSubmit } = await open()
    await userEvent.type(input, 'xyz{Enter}')
    expect(await screen.findByText(/^Nothing found/)).toBeVisible()
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('keeps the lists usable when the search fails', async () => {
    answer = () => new HttpResponse(null, { status: 429 })
    const { input, onSelect } = await open()
    await userEvent.type(input, 'wiring')
    expect(await screen.findByText(/^The search did not work/)).toBeVisible()
    await userEvent.selectOptions(screen.getByLabelText('Category'), '1')
    await userEvent.selectOptions(screen.getByLabelText('Subcategory'), '11')
    await userEvent.selectOptions(screen.getByLabelText('Skill'), '101')
    await userEvent.click(screen.getByRole('button', { name: 'Select skill' }))
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: 101, name: 'House Wiring' }))
  })

  it('does not offer the results of an earlier text while the next ones load', async () => {
    const { input } = await open()
    await userEvent.type(input, 'cleaning')
    expect(await screen.findByRole('button', { name: /^House Cleaning/ })).toBeVisible()
    answer = () => new Promise<Response>(() => {})
    await userEvent.type(input, ' x')
    expect(screen.queryByRole('button', { name: /^House Cleaning/ })).not.toBeInTheDocument()
    expect(screen.getByText('Searching…')).toBeVisible()
  })

  it('waits for two characters', async () => {
    const { input } = await open()
    await userEvent.type(input, 'घ')
    await act(() => new Promise((resolve) => setTimeout(resolve, 400)))
    expect(searches).toEqual([])
  })
})

describe('nameMatches', () => {
  const entry = { name: 'Fuel And Vehicle Upkeep', name_ne: 'भर्‍याङ र बिजुलीको काम' }
  it.each([
    ['vehicle fu', true],
    ['बिजुली', true],
    ['भर्याङ', true], // the same word without its invisible joiner
    ['जुली', false], // inside a word
    ['काम गाडी', false],
    ['', false],
    ['—', false],
  ])('%s: %s', (typed, expected) => expect(nameMatches(entry, typed)).toBe(expected))
})
