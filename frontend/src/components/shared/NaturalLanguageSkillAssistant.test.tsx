import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { renderWithProviders } from '@/test/utils'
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
    expect(await screen.findByText(/House Wiring · required/)).toBeInTheDocument()
    expect(screen.getByText(/Needs manual review: panel work/)).toBeInTheDocument()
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
    expect(await screen.findByText(/need manual review and cannot be added/i)).toBeInTheDocument()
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
    expect(await screen.findByText(/House Wiring · requirement not specified/)).toBeInTheDocument()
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
        contradiction_check: 'unavailable',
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
})
