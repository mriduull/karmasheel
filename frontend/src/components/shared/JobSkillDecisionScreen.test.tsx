import '@/i18n'
import { describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { renderWithProviders } from '@/test/utils'
import { buildEmployerJobFixture } from '@/test/fixtures'
import type { SkillMatch } from '@/types/profile'
import { JobSkillDecisionScreen } from './JobSkillDecisionScreen'

const SKILLS = {
  A: { id: 1, name: 'House Wiring', subcategory: 'Electrical' },
  B: { id: 2, name: 'Fan Installation', subcategory: 'Electrical' },
  C: { id: 3, name: 'Switch Repair', subcategory: 'Electrical' },
}
type Key = keyof typeof SKILLS

/** An automatic match that offers every other skill as a replacement. */
const fuzzy = (term: string, key: Key): SkillMatch => ({
  input_term: term, method: 'fuzzy', confidence: 90, matched_skill: SKILLS[key], matched_skill_was_selected: true,
  suggestions: Object.values(SKILLS).filter((skill) => skill !== SKILLS[key]).map((skill) => ({ ...skill, confidence: 80 })),
})

function setup(required: SkillMatch[], preferred: SkillMatch[] = []) {
  const skills = (matches: SkillMatch[]) => [...new Set(matches.map((match) => match.matched_skill!))]
  const job = buildEmployerJobFixture({
    required_skills: skills(required), preferred_skills: skills(preferred),
    required_skill_matches: required, preferred_skill_matches: preferred,
  })
  const bodies: Array<{ required_skills_input: string[]; preferred_skills_input: string[] }> = []
  server.use(
    http.patch(`${API_ROOT}/jobs/${job.id}/`, async ({ request }) => {
      bodies.push((await request.json()) as (typeof bodies)[number])
      return HttpResponse.json(job)
    }),
  )
  const user = userEvent.setup()
  renderWithProviders(<JobSkillDecisionScreen job={job} wasCreated />)
  const card = (term: string) => within(screen.getByRole('region', { name: `Review match for ${term}` }))
  return {
    replace: (term: string, key: Key) =>
      user.click(card(term).getByRole('button', { name: new RegExp(`^${SKILLS[key].name}`) })),
    keep: (term: string) => user.click(card(term).getByRole('button', { name: 'Keep this match' })),
    sendForReview: (term: string) => user.click(card(term).getByRole('button', { name: /send original for review/ })),
    save: async () => {
      await user.click(screen.getByRole('button', { name: 'Save skill decisions' }))
      await waitFor(() => expect(bodies).toHaveLength(1))
      return [bodies[0].required_skills_input, bodies[0].preferred_skills_input]
    },
  }
}

const names = (...keys: Key[]) => keys.map((key) => SKILLS[key].name)

describe('JobSkillDecisionScreen', () => {
  it('keeps a chosen replacement when the automatic match for the same skill is replaced', async () => {
    const form = setup([fuzzy('term a', 'A'), fuzzy('term b', 'B')])
    await form.replace('term a', 'B')
    await form.replace('term b', 'C')
    expect(await form.save()).toEqual([names('B', 'C'), []])
  })

  it('keeps a chosen replacement when the automatic match for the same skill is sent for review', async () => {
    const form = setup([fuzzy('term a', 'A'), fuzzy('term b', 'B')])
    await form.replace('term a', 'B')
    await form.sendForReview('term b')
    expect(await form.save()).toEqual([names('B'), []])
  })

  it('removes a skill that only the replaced automatic match supported', async () => {
    const form = setup([fuzzy('term a', 'A')])
    await form.replace('term a', 'C')
    expect(await form.save()).toEqual([names('C'), []])
  })

  it('keeps a skill confirmed through another phrase', async () => {
    const form = setup([fuzzy('term a', 'A'), fuzzy('other a', 'A')])
    await form.keep('other a')
    await form.replace('term a', 'C')
    expect(await form.save()).toEqual([names('A', 'C'), []])
  })

  it('forgets a choice that later moved to the other list', async () => {
    const form = setup([fuzzy('term a', 'A')], [fuzzy('term c', 'C')])
    await form.replace('term a', 'B')
    await form.replace('term c', 'B')
    expect(await form.save()).toEqual([[], names('B')])
  })
})
