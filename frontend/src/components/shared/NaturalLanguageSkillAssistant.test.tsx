import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { lineWithText, renderWithProviders } from '@/test/utils'
import type { OccupationalRequirement } from '@/types/taxonomy'
import { NaturalLanguageSkillAssistant } from './NaturalLanguageSkillAssistant'

describe('NaturalLanguageSkillAssistant', () => {
  it('requires reconfirmation whenever the transmission preview changes', async () => {
    const user = userEvent.setup()
    renderWithProviders(<NaturalLanguageSkillAssistant context="worker" onAcceptSkill={vi.fn()} />)
    const input = screen.getByLabelText('Describe your work experience')
    const submit = screen.getByRole('button', { name: 'Suggest skills' })
    await user.type(input, 'I am a cook')
    await user.click(screen.getByRole('checkbox'))
    expect(submit).toBeEnabled()
    await user.type(input, ' and baker')
    expect(screen.getByRole('checkbox')).not.toBeChecked()
    expect(submit).toBeDisabled()
  })

  it('shows validated suggestions and adds only after confirmation', async () => {
    const onAccept = vi.fn()
    server.use(
      http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () => HttpResponse.json({
        language: 'mixed', provider_used: true, provider_error: null,
        local_skill_suggestions: [{ id: 2, name: 'House Wiring', category: 'Construction', subcategory: 'Electrical', input_phrase: 'wiring', requirement: 'required', evidence: 'explicit' }],
        esco_skill_suggestions: [],
        occupation_suggestions: [{ phrase: 'electrician', normalized_english: 'electrician', evidence: 'explicit', concept: null }],
        unresolved_terms: ['panel work'], negated_skills: [], requires_confirmation: true,
      })),
    )
    const user = userEvent.setup()
    renderWithProviders(<NaturalLanguageSkillAssistant context="job" onAcceptSkill={onAccept} />)
    await user.type(screen.getByLabelText('Describe the work needed'), 'म house wiring गर्छु')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
    expect(await screen.findByText(lineWithText(/House Wiring · required/))).toBeInTheDocument()
    expect(within(screen.getByRole('list', { name: 'Could not be confirmed' })).getByText('“panel work”')).toBeInTheDocument()
    expect(onAccept).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Add' }))
    expect(onAccept).toHaveBeenCalledWith('House Wiring', 'required', false)
  })

  it('keeps manual workflow available after an API failure', async () => {
    server.use(
      http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () =>
        HttpResponse.json({ detail: 'Unavailable' }, { status: 503 }),
      ),
    )
    const user = userEvent.setup()
    renderWithProviders(<NaturalLanguageSkillAssistant context="worker" onAcceptSkill={vi.fn()} />)
    await user.type(screen.getByLabelText('Describe your work experience'), 'I am a cook')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/try again|manually|wrong/i)
    expect(screen.getByRole('textbox')).toBeEnabled()
  })

  it('does not offer non-equivalent ESCO concepts as addable skills', async () => {
    const onAccept = vi.fn()
    server.use(
      http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () => HttpResponse.json({
        language: 'en', provider_used: true, provider_error: null,
        local_skill_suggestions: [],
        esco_skill_suggestions: [{
          concept_uri: 'esco:related', preferred_label: 'Electrical wire accessories',
          input_phrase: 'wiring', relation: 'related', requirement: 'required', evidence: 'explicit',
          confirmation_eligible: false, exact_requirement_eligible: false,
          mapping_status: 'non_equivalent_review_only',
        }],
        occupation_suggestions: [], unresolved_terms: ['wiring'], negated_skills: [],
        validated_qualifications: [], requires_confirmation: true,
      })),
    )
    const user = userEvent.setup()
    renderWithProviders(<NaturalLanguageSkillAssistant context="job" onAcceptSkill={onAccept} />)
    await user.type(screen.getByLabelText('Describe the work needed'), 'wiring required')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
    expect(await screen.findByText(lineWithText(/^Electrical wire accessories · related, but not the same skill \(“wiring”\) · from ESCO/))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add' })).not.toBeInTheDocument()
    expect(onAccept).not.toHaveBeenCalled()
  })

  it('never offers negated or not-mandatory evidence as addable skills', async () => {
    const onAccept = vi.fn()
    const evidence = { source_evidence: 'source', source_evidence_literal: true, normalized_english: 'painting' }
    server.use(
      http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () => HttpResponse.json({
        language: 'en', provider_used: true, provider_error: null,
        local_skill_suggestions: [{ id: 9, name: 'First Aid Response', category: 'Care', subcategory: 'Care', input_phrase: 'first aid', requirement: 'preferred', evidence: 'explicit' }],
        esco_skill_suggestions: [], occupation_suggestions: [], unresolved_terms: [],
        negated_skills: [{ phrase: 'painting', normalized_english: 'painting' }],
        contextual_skills: ['ability', 'excluded', 'not_mandatory', 'unspecified'].map((negation_type) => ({
          ...evidence, phrase: `painting ${negation_type}`, assertion_type: 'excluded_job_requirement', assignment_eligible: false, negation_type,
        })),
        occupation_evidence: [{ ...evidence, phrase: 'plumber', assertion_type: 'negated_occupation', suggestion_eligible: false, verified_identity: false, negation_type: 'not_sought' }],
        validated_experience: [{ phrase: 'a', assertion_type: 'experience_not_mandatory' }, { phrase: 'b', assertion_type: 'negated_experience' }],
        validated_qualifications: [], requires_confirmation: true,
      })),
    )
    const user = userEvent.setup()
    renderWithProviders(<NaturalLanguageSkillAssistant context="job" onAcceptSkill={onAccept} />)
    await user.type(screen.getByLabelText('Describe the work needed'), 'painting not required')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
    const add = await screen.findAllByRole('button', { name: 'Add' })
    expect(add).toHaveLength(1)
    expect(screen.queryByText(/painting (ability|excluded|not_mandatory|unspecified)|plumber/)).not.toBeInTheDocument()
    await user.click(add[0])
    expect(onAccept).toHaveBeenCalledExactlyOnceWith('First Aid Response', 'preferred', false)
  })

  it('discloses external processing without claiming one specific provider', async () => {
    const user = userEvent.setup()
    renderWithProviders(<NaturalLanguageSkillAssistant context="worker" onAcceptSkill={vi.fn()} />)
    await user.type(screen.getByLabelText('Describe your work experience'), 'I am a cook')
    expect(screen.getByText(/sent to an external AI provider \(Google Gemini or Groq\)/)).toBeInTheDocument()
    expect(screen.queryByText(/sent to Gemini/i)).not.toBeInTheDocument()
    expect(screen.getByRole('checkbox')).not.toBeChecked()
    expect(screen.getByRole('button', { name: 'Suggest skills' })).toBeDisabled()
  })

  it.each([
    [undefined, 'Add as preferred', 'preferred'],
    ['unspecified', 'Add as required', 'required'],
    ['claimed', 'Add as preferred', 'preferred'],
  ])('asks for the requirement when a job skill is labelled %s', async (requirement, button, expected) => {
    const onAccept = vi.fn()
    server.use(
      http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () => HttpResponse.json({
        language: 'unknown', provider_used: false, provider_error: 'feature_disabled',
        local_skill_suggestions: [{ id: 2, name: 'House Wiring', category: 'Construction', subcategory: 'Electrical', input_phrase: 'house wiring', requirement }],
        esco_skill_suggestions: [], occupation_suggestions: [], unresolved_terms: [], negated_skills: [], requires_confirmation: true,
      })),
    )
    const user = userEvent.setup()
    function Form() {
      const [selected, setSelected] = useState<OccupationalRequirement | null>(null)
      return (
        <NaturalLanguageSkillAssistant
          context="job"
          selectedAs={() => selected}
          onAcceptSkill={(...args) => {
            onAccept(...args)
            setSelected(args[1])
          }}
        />
      )
    }
    renderWithProviders(<Form />)
    await user.type(screen.getByLabelText('Describe the work needed'), 'house wiring')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
    expect(await screen.findByText(lineWithText(/House Wiring · requirement not specified/))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add' })).not.toBeInTheDocument()
    expect(onAccept).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: button }))
    expect(onAccept).toHaveBeenCalledExactlyOnceWith('House Wiring', expected, false)
    expect(screen.getByRole('button', { name: 'Added' })).toBeDisabled()
  })

  describe('semantic retrieval results', () => {
    const review = (id: number, name: string, relation: string) => ({
      id, name, category: 'Food', subcategory: 'Cooking', input_phrase: 'cook fish', relation, requirement: 'claimed',
      evidence: 'explicit', confirmation_eligible: false, exact_requirement_eligible: false, mapping_status: 'non_equivalent_review_only',
    })

    async function analyze(overrides: Record<string, unknown>, onAccept = vi.fn()) {
      server.use(
        http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, () => HttpResponse.json({
          language: 'en', provider_used: true, provider_error: null, local_skill_suggestions: [],
          local_skill_review_suggestions: [], esco_skill_suggestions: [], occupation_suggestions: [],
          unresolved_terms: [], negated_skills: [], semantic_retrieval: 'used', requires_confirmation: true, ...overrides,
        })),
      )
      const user = userEvent.setup()
      renderWithProviders(<NaturalLanguageSkillAssistant context="worker" onAcceptSkill={onAccept} />)
      await user.type(screen.getByLabelText('Describe your work experience'), 'I cook fish')
      await user.click(screen.getByRole('checkbox'))
      await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
      return { user, onAccept }
    }

    it('lists non-equivalent skills with plain labels and no way to add them', async () => {
      const { user, onAccept } = await analyze({
        local_skill_suggestions: [{ id: 9, name: 'Fish Cleaning', category: 'Food', subcategory: 'Cooking', input_phrase: 'fish', requirement: 'claimed' }],
        local_skill_review_suggestions: [
          { ...review(1, 'General Cooking', 'broader'), score: 0.9123 }, review(2, 'Grill Cooking', 'narrower'),
          review(3, 'Food Serving', 'related'), review(9, 'Fish Cleaning', 'related'),
        ],
        unresolved_terms: ['cook fish'],
      })
      const list = await screen.findByRole('list', { name: 'Similar skills, for review only' })
      const items = within(list).getAllByRole('listitem').map((item) => item.textContent)
      expect(items).toEqual([
        'General Cooking · more general than what you described (“cook fish”)',
        'Grill Cooking · more specific than what you described (“cook fish”)',
        'Food Serving · related, but not the same skill (“cook fish”)',
      ])
      expect(within(list).queryByRole('button')).not.toBeInTheDocument()
      expect(screen.queryByText(/0\.9123/)).not.toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: 'Add' }))
      expect(onAccept).toHaveBeenCalledExactlyOnceWith('Fish Cleaning', 'claimed', false)
    })

    it('offers no way to add skills whose contradiction check was unavailable', async () => {
      const { onAccept } = await analyze({
        contradiction_check: 'incomplete',
        local_skill_review_suggestions: [{ ...review(1, 'General Cooking', 'related'), review_reason: 'contradiction_not_checked' }],
        esco_skill_suggestions: [{
          concept_uri: 'esco:1', preferred_label: 'prepare fish', input_phrase: 'cook fish', relation: 'related',
          requirement: 'claimed', evidence: 'explicit', confirmation_eligible: false, exact_requirement_eligible: false,
          mapping_status: 'non_equivalent_review_only', review_reason: 'contradiction_not_checked',
        }],
        negated_skills: [{ phrase: 'cook meat', normalized_english: 'cook meat' }],
        unresolved_terms: ['cook fish'],
      })
      expect(await screen.findByText(/General Cooking/)).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /^Add/ })).not.toBeInTheDocument()
      expect(onAccept).not.toHaveBeenCalled()
    })

    it('explains unavailable similar-skill suggestions without internal details', async () => {
      await analyze({ semantic_retrieval: 'unavailable', unresolved_terms: ['cook fish'] })
      expect(await screen.findByText(/similar-skill suggestions are unavailable right now/i)).toBeInTheDocument()
      expect(screen.queryByText(/index|model|embedding|semantic/i)).not.toBeInTheDocument()
      expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    })

    it.each(['disabled', 'not_needed', 'used', undefined])('stays quiet when retrieval is %s', async (status) => {
      await analyze({ semantic_retrieval: status, local_skill_review_suggestions: undefined })
      expect(await screen.findByText(/No skills were suggested/)).toBeInTheDocument()
      expect(screen.queryByText(/unavailable/i)).not.toBeInTheDocument()
    })
  })

  describe('presentation', () => {
    const local = { id: 2, name: 'House Wiring', category: 'Work', subcategory: 'Electrical', input_phrase: 'ghar wiring', requirement: 'claimed', evidence: 'explicit' }
    const esco = {
      concept_uri: 'esco:1', preferred_label: 'lay pipes', input_phrase: 'pipe work', relation: 'equivalent', requirement: 'claimed',
      evidence: 'explicit', confirmation_eligible: true, exact_requirement_eligible: false, mapping_status: 'equivalent_pending_confirmation',
    }
    const claim = (phrase: string, extra: Record<string, unknown> = {}) => ({
      phrase, normalized_english: phrase, assertion_type: 'x', assignment_eligible: false,
      source_evidence: phrase, source_evidence_literal: true, reason: null, unresolved_qualifiers: [], ...extra,
    })
    const empty = {
      language: 'en', provider_used: true, provider_error: null, local_skill_suggestions: [],
      esco_skill_suggestions: [], occupation_suggestions: [], unresolved_terms: [], negated_skills: [], requires_confirmation: true,
    }

    async function submit(respond: () => Response | Promise<Response>, props: Partial<Parameters<typeof NaturalLanguageSkillAssistant>[0]> = {}) {
      server.use(http.post(`${API_ROOT}/taxonomy/analyze-occupational-text/`, respond as never))
      const user = userEvent.setup()
      renderWithProviders(<NaturalLanguageSkillAssistant context="worker" onAcceptSkill={vi.fn()} {...props} />)
      await user.type(screen.getByRole('textbox'), 'work')
      await user.click(screen.getByRole('checkbox'))
      await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
    }
    const show = (overrides: Record<string, unknown>, props = {}) => submit(() => HttpResponse.json({ ...empty, ...overrides }), props)
    const items = async (name: string) =>
      within(await screen.findByRole('list', { name })).getAllByRole('listitem').map((item) => item.textContent)

    it('separates confirmable, ESCO-only, review-only, unresolved and negated claims', async () => {
      await show({
        local_skill_suggestions: [local],
        local_skill_review_suggestions: [{ ...local, id: 3, name: 'Fan Repair', input_phrase: 'fans', relation: 'broader' }],
        esco_skill_suggestions: [esco],
        unresolved_terms: ['masu katne', 'paint'],
        negated_skills: [{ phrase: 'paint', normalized_english: 'paint' }, { phrase: 'Paint', normalized_english: 'paint' }],
        contextual_skills: [
          claim('ghar wiring', { unresolved_qualifiers: ['old houses'] }),
          claim('masu katne', { normalized_english: 'cut meat', reason: 'learning_is_not_possessed_skill' }),
          claim('paint', { reason: 'negated_clause', negation_type: 'ability' }),
        ],
      })
      expect(await items('Skills you can add')).toEqual([
        'House Wiring · from your descriptionYou wrote “ghar wiring”Check this detail, which the skill may not cover: “old houses”Add',
      ])
      expect(await items('Not in our skill list yet')).toEqual(['lay pipes · from your descriptionYou wrote “pipe work”Add'])
      expect(screen.getByText(/sent to our team for review when you save this form. It is not saved as a matching skill/)).toBeInTheDocument()
      expect(await items('Similar skills, for review only')).toEqual(['Fan Repair · more general than what you described (“fans”)'])
      expect(await items('Could not be confirmed')).toEqual(['“masu katne” (read as “cut meat”) · described as something to learn'])
      expect(await items('Read as a “no”, so not suggested')).toEqual(['“paint” · described as something you do not do'])
      expect(screen.getAllByRole('button', { name: 'Add' })).toHaveLength(2)
    })

    it.each([
      ['possible_contradiction', 'may conflict with something your description rules out'],
      ['contradiction_not_checked', 'could not be checked against what your description rules out'],
      ['contradictory_provider_claims', 'read as both a yes and a no in your description'],
      ['some_future_reason', 'needs a manual check'],
      ['constructor', 'needs a manual check'],
    ])('explains review reason %s instead of its placeholder relation', async (review_reason, text) => {
      await show({ local_skill_review_suggestions: [{ ...local, relation: 'related', review_reason }] })
      expect(await items('Similar skills, for review only')).toEqual([`House Wiring · ${text} (“ghar wiring”)`])
      expect(screen.queryByText(new RegExp(review_reason))).not.toBeInTheDocument()
    })

    it('uses neutral wording for unknown relations, reasons and occupation mappings', async () => {
      await show({
        local_skill_review_suggestions: [{ ...local, relation: 'overlapping' }],
        unresolved_terms: ['thing'],
        negated_skills: [{ phrase: 'other', normalized_english: 'other' }],
        contextual_skills: [claim('thing', { reason: 'new_reason' }), claim('other', { negation_type: 'new_type' })],
        occupation_suggestions: [{ phrase: 'x', normalized_english: 'x', explicit: true, concept: { concept_uri: 'o:1', preferred_label: 'Cook', relation: 'new_relation' } }],
      })
      expect(await items('Similar skills, for review only')).toEqual(['House Wiring · not confirmed as the same skill (“ghar wiring”)'])
      expect(await items('Could not be confirmed')).toEqual(['“thing” · needs a manual check'])
      expect(await items('Read as a “no”, so not suggested')).toEqual(['“other”'])
      expect(screen.getByText(/Cook \(not confirmed as the same occupation\)/)).toBeInTheDocument()
      expect(screen.queryByText(/new_|overlapping/)).not.toBeInTheDocument()
    })

    it('renders without the optional fields', async () => {
      await show({ unresolved_terms: ['thing'], negated_skills: undefined, occupation_suggestions: undefined })
      const list = within(await screen.findByRole('list', { name: 'Could not be confirmed' }))
      expect(list.getByText('“thing”')).toBeInTheDocument()
      expect(list.getByRole('button', { name: 'Add for admin review' })).toBeEnabled()
    })

    it('leaves invalid and already selected phrases out of admin review', async () => {
      await show(
        { unresolved_terms: ['123', 'x'.repeat(151), 'wiring'] },
        { selectedAs: (name: string) => name === 'wiring' ? 'claimed' : null },
      )
      const list = within(await screen.findByRole('list', { name: 'Could not be confirmed' }))
      expect(list.queryByRole('button')).not.toBeInTheDocument()
      expect(list.getByText('Added')).toBeInTheDocument()
      expect(list.queryByText(/Not submitted yet/)).not.toBeInTheDocument()
    })

    it.each([
      ['incomplete', true], ['new_value', true], ['complete', false], ['not_needed', false], [undefined, false],
    ])('mentions an unconfirmed conflict check only when it is %s', async (contradiction_check, shown) => {
      await show({ contradiction_check })
      await screen.findByText(/No skills were suggested/)
      expect(screen.queryAllByText(/could not confirm that every suggestion was checked/)).toHaveLength(shown ? 1 : 0)
    })

    it('tells a pending ESCO name from one that a save already sent', async () => {
      await show(
        { esco_skill_suggestions: [esco, { ...esco, concept_uri: 'esco:2', preferred_label: 'weld pipes' }] },
        { selectedAs: (name: string) => (name === 'lay pipes' ? 'claimed' : null), isPendingReview: (name: string) => name === 'lay pipes', isSentForReview: (name: string) => name === 'weld pipes' },
      )
      const [pending, sent] = await items('Not in our skill list yet')
      expect(pending).toContain('Not submitted yet. Save to send it for review.')
      expect(sent).toMatch(/Sent for review$/)
    })

    it.each([
      ['feature_disabled', /AI suggestions are turned off/],
      ['quota_deferred', /reached its usage limit/],
      ['timeout', /took too long/],
      ['new_code', /AI suggestions are not available right now/],
    ])('explains provider error %s and points to manual entry', async (provider_error, text) => {
      await show({ provider_used: false, provider_error, local_skill_suggestions: [local] })
      expect(await screen.findByText(text)).toHaveTextContent(/add skills manually below/)
      expect(screen.getByRole('button', { name: 'Add' })).toBeEnabled()
      expect(screen.queryByText(new RegExp(provider_error))).not.toBeInTheDocument()
    })

    it('shows why the text was refused', async () => {
      await submit(() => HttpResponse.json({ text: ['Remove contact details.'] }, { status: 400 }))
      expect(await screen.findByRole('alert')).toHaveTextContent('Remove contact details. You can still add skills manually below.')
    })

    it.each([
      ['loading', 200, true], ['ready', 200, false], ['new_state', 200, false], [undefined, 503, false],
    ])('asks for readiness once and never waits for it (%s, %s)', async (semantic, status, starting) => {
      let requests = 0
      let finish = () => {}
      const analysis = new Promise<void>((resolve) => { finish = resolve })
      let settled = () => {}
      const readiness = new Promise<void>((resolve) => { settled = resolve })
      server.use(http.get(`${API_ROOT}/readiness/`, () => {
        requests += 1
        settled()
        return HttpResponse.json({ status: 'x', semantic }, { status })
      }))
      await submit(async () => {
        await analysis
        return HttpResponse.json({ ...empty, semantic_retrieval: 'unavailable' })
      })
      await readiness
      expect(screen.getByText(/Checking your description/)).toHaveTextContent(/keep adding skills manually below/)
      if (starting) expect(await screen.findByText(/Similar-skill search is still starting/)).toBeInTheDocument()
      finish()
      const note = await screen.findByText(/similar-skill suggestions are unavailable right now/)
      expect(note.textContent?.includes('still starting')).toBe(starting)
      expect(requests).toBe(1)
    })

    it('renders when the local suggestions are omitted', async () => {
      await show({ local_skill_suggestions: undefined, local_skill_review_suggestions: [{ ...local, relation: 'broader' }] })
      expect(await items('Similar skills, for review only')).toHaveLength(1)
    })

    it('ignores a late readiness answer that belongs to an earlier analysis', async () => {
      let answerFirst = () => {}
      const first = new Promise<void>((resolve) => { answerFirst = resolve })
      let finishSecond = () => {}
      const second = new Promise<void>((resolve) => { finishSecond = resolve })
      let checks = 0
      let analyses = 0
      server.use(http.get(`${API_ROOT}/readiness/`, async () => {
        checks += 1
        if (checks > 1) return HttpResponse.json({ status: 'ready', semantic: 'ready' })
        await first
        return HttpResponse.json({ status: 'ready', semantic: 'loading' })
      }))
      await submit(async () => {
        analyses += 1
        if (analyses > 1) await second
        return HttpResponse.json({ ...empty, semantic_retrieval: 'unavailable' })
      })
      await screen.findByText(/similar-skill suggestions are unavailable/)
      await userEvent.click(screen.getByRole('button', { name: 'Suggest skills' }))
      await waitFor(() => expect([checks, analyses]).toEqual([2, 2]))
      answerFirst()
      await act(() => new Promise((resolve) => setTimeout(resolve, 100)))
      expect(screen.getByText(/Checking your description/)).not.toHaveTextContent(/still starting/)
      finishSecond()
      expect(await screen.findByText(/similar-skill suggestions are unavailable/)).not.toHaveTextContent(/still starting/)
    })

    it('shows results even when readiness never answers', async () => {
      server.use(http.get(`${API_ROOT}/readiness/`, () => new Promise<never>(() => {})))
      await show({ local_skill_suggestions: [local] })
      expect(await screen.findByRole('list', { name: 'Skills you can add' })).toBeInTheDocument()
    })
  })
})
