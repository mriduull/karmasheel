import { describe, expect, it } from 'vitest'
import { failureMessage, fieldMessage, parseErrorResponse, toFieldErrors } from '@/api/errors'
import i18next from './index'
import { fieldErrorText, isMessageReference, serverText, type MessageReference } from './messages'

const english = i18next.getFixedT('en')
const nepali = i18next.getFixedT('ne')

/** A body as the API sends it, read the way the app reads it. */
const failure = (body: unknown, status = 400) =>
  parseErrorResponse(new Response(JSON.stringify(body), { status }))

describe('serverText', () => {
  it('words a code in the current language, with its parameters', () => {
    const reference = { code: 'match_distance', params: { distance_km: '2.0' } }
    expect(serverText(english, '(sent)', reference)).toBe('Located 2.0 km from the job.')
    expect(serverText(nepali, '(sent)', reference)).toBe('काम गर्ने ठाउँबाट 2.0 किमि टाढा।')
  })

  it('picks the plural form and names skills and statuses', () => {
    const advice = (count: number) => ({
      code: 'advisory_learn_skill',
      params: { skill: { id: 6, name: 'Tile Installation' }, count },
    })
    expect(serverText(english, '', advice(1))).toMatch(/^Learning Tile Installation .* 1 near-miss job that requires it\.$/)
    expect(serverText(english, '', advice(2))).toMatch(/ 2 near-miss jobs that require it\.$/)
    expect(serverText(nepali, '', advice(2))).toContain('Tile Installation')

    const transition = {
      code: 'application_transition_not_allowed',
      params: { from_status: 'APPLIED', to_status: 'COMPLETED' },
    }
    expect(serverText(english, '', transition)).toBe('Cannot transition application from APPLIED to COMPLETED.')
    expect(serverText(nepali, '', transition)).toBe(
      'आवेदनको अवस्था “आवेदन दिइएको” बाट “काम सकिएको” मा लैजान मिल्दैन।',
    )
  })

  it('shows a value literally, even if it looks like a template', () => {
    const reference = { code: 'choice_invalid', params: { value: '$t(errors.generic) {{value}} <b>' } }
    expect(serverText(english, '', reference)).toBe('"$t(errors.generic) {{value}} <b>" is not a valid choice.')
  })

  it.each<[string, MessageReference | null | undefined]>([
    ['no code', undefined],
    ['no code in a list of codes', null],
    ['an unknown code', { code: 'added_later', params: {} }],
    ['an inherited name', { code: 'constructor', params: {} }],
    ['a missing parameter', { code: 'match_distance', params: {} }],
    ['a count that is not a number', { code: 'throttled_wait', params: { count: 'soon' } }],
  ])('falls back to the sent text for %s', (_, reference) => {
    expect(serverText(nepali, 'As sent.', reference)).toBe('As sent.')
  })

  it('refuses malformed references', () => {
    for (const value of [null, 'x', [], {}, { code: 1, params: {} }, { code: 'a' }, { code: 'a', params: [] }]) {
      expect(isMessageReference(value)).toBe(false)
    }
  })
})

describe('error bodies', () => {
  it('translate a detail and keep the original text', async () => {
    const error = await failure(
      { detail: 'Job not found.', localization: [{ path: ['detail'], code: 'job_not_found', params: {} }] },
      404,
    )
    expect(error.detail).toBe('Job not found.')
    expect(failureMessage(error, english)).toBe('Job not found.')
    expect(failureMessage(error, nepali)).toBe('काम भेटिएन।')
  })

  it('translate each of several messages on a field and leave the others', async () => {
    const error = await failure({
      password: ['This password is too short. It must contain at least 8 characters.', 'Added later.'],
      localization: [{ path: ['password', 0], code: 'password_too_short', params: { min_length: 8 } }],
    })
    expect(error.fieldErrors).toEqual({
      password: ['This password is too short. It must contain at least 8 characters.', 'Added later.'],
    })
    const stored = toFieldErrors(error)!.password
    expect(fieldErrorText(english, stored)).toBe(error.fieldErrors!.password.join(' '))
    expect(fieldErrorText(nepali, stored)).toBe(
      'यो पासवर्ड धेरै छोटो छ। यसमा कम्तीमा 8 अक्षर हुनुपर्छ। Added later.',
    )
  })

  it('read errors nested in a list, once each, and texts without a list', async () => {
    const letter = 'Enter a skill containing at least one letter.'
    const code = 'skill_needs_letter'
    const nested = await failure({
      skill_input: { '0': [letter], '3': [letter] },
      localization: [
        { path: ['skill_input', '0', 0], code, params: {} },
        { path: ['skill_input', '3', 0], code, params: {} },
      ],
    })
    expect(fieldMessage(nested, 'skill_input', english)).toBe(letter)
    expect(failureMessage(nested, nepali)).toBe('सीपमा कम्तीमा एउटा अक्षर हुनुपर्छ।')

    const bare = await failure({
      text: 'Remove contact details, links, and exact address information before AI processing.',
      localization: [{ path: ['text'], code: 'analysis_personal_details', params: {} }],
    })
    expect(fieldMessage(bare, 'text', nepali)).toBe('एआईलाई पठाउनुअघि फोन, इमेल, लिङ्क र पूरा ठेगाना हटाउनुहोस्।')
  })

  it('work without codes, and with malformed ones, as before', async () => {
    for (const localization of [undefined, null, 'x', {}, [null, 1, { path: ['detail'], code: 5 }]]) {
      const error = await failure({ detail: 'Plain.', localization })
      expect(failureMessage(error, nepali)).toBe('Plain.')
    }
    const other = await failure({ title: ['Plain.'], localization: 'x' })
    expect(other.fieldErrors).toEqual({ title: ['Plain.'] })
    expect((await failure({})).fieldErrors).toBeNull()
    expect(failureMessage(await failure('oops', 500), nepali)).toBe('केही गडबड भयो — फेरि प्रयास गर्नुहोस्।')
  })
})
