import { describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { renderWithProviders } from '@/test/utils'
import { NaturalLanguageSkillAssistant } from './NaturalLanguageSkillAssistant'

describe('NaturalLanguageSkillAssistant', () => {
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
    await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
    expect(await screen.findByText(/House Wiring · required/)).toBeInTheDocument()
    expect(screen.getByText(/Needs manual review: panel work/)).toBeInTheDocument()
    expect(onAccept).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Add' }))
    expect(onAccept).toHaveBeenCalledWith('House Wiring', 'required')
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
    await user.click(screen.getByRole('button', { name: 'Suggest skills' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/try again|manually|wrong/i)
    expect(screen.getByRole('textbox')).toBeEnabled()
  })
})
