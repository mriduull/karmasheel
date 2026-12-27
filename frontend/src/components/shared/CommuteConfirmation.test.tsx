import i18next from '@/i18n'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { renderWithProviders, resetAuthStore, setAuthenticatedUser } from '@/test/utils'
import { buildApplicationFixture, buildCommuteConfirmationFixture } from '@/test/fixtures'
import { en } from '@/i18n/locales/en'
import { ne } from '@/i18n/locales/ne'
import type { CommuteConfirmation } from '@/types/commute'
import type { CurrentUser } from '@/types/user'
import { ApplicantCard } from './ApplicantCard'
import { CommuteConfirmationList } from './CommuteConfirmationList'
import { CommuteConfirmationPanel } from './CommuteConfirmationPanel'

const WORKER: CurrentUser = {
  id: 1, username: 'demo_worker', email: 'worker@example.com', phone_number: '9811100011', role: 'WORKER', is_contact_verified: true,
}
const PATH = `${API_ROOT}/jobs/5/commute-confirmation/`
const CONFIRM = en.server.commute_confirm_action
const WITHDRAW = en.server.commute_withdraw_action

/** Every change that is sent, as [method, body]. */
let changes: [string, unknown][]
let reads: number
let current: CommuteConfirmation

function mockApi(state: CommuteConfirmation) {
  current = state
  server.use(
    http.get(PATH, () => {
      reads += 1
      return HttpResponse.json(current)
    }),
    http.post(PATH, async ({ request }) => {
      changes.push(['POST', await request.json()])
      current = buildCommuteConfirmationFixture({ commute: 'confirmed' })
      return HttpResponse.json(current)
    }),
    http.delete(PATH, () => {
      changes.push(['DELETE', null])
      current = buildCommuteConfirmationFixture()
      return new HttpResponse(null, { status: 204 })
    }),
  )
}

beforeEach(() => {
  changes = []
  reads = 0
  setAuthenticatedUser(WORKER)
})
afterEach(async () => {
  resetAuthStore()
  await act(() => i18next.changeLanguage('en'))
})

describe('CommuteConfirmationPanel', () => {
  it('shows the employer, the workplace and the notice, and sends that workplace unchanged', async () => {
    const state = buildCommuteConfirmationFixture()
    mockApi(state)
    const { container } = renderWithProviders(<CommuteConfirmationPanel jobId={5} />)
    const button = await screen.findByRole('button', { name: CONFIRM })
    expect(screen.getByText('Kathmandu Home Services Pvt. Ltd.')).toBeInTheDocument()
    expect(screen.getByText('Baneshwor, Kathmandu')).toBeInTheDocument()
    expect(screen.getByText(en.server.commute_confirmation_notice)).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
    expect(changes).toEqual([])

    await userEvent.click(button)
    expect(await screen.findByText(en.server.commute_confirmation_active)).toBeInTheDocument()
    expect(changes).toEqual([['POST', { workplace: state.workplace }]])
  })

  it('can be withdrawn', async () => {
    mockApi(buildCommuteConfirmationFixture({ commute: 'confirmed' }))
    renderWithProviders(<CommuteConfirmationPanel jobId={5} />)
    await userEvent.click(await screen.findByRole('button', { name: WITHDRAW }))
    expect(await screen.findByRole('button', { name: CONFIRM })).toBeInTheDocument()
    expect(changes).toEqual([['DELETE', null]])
  })

  it('shows a workplace that has just changed and leaves the decision to the worker', async () => {
    mockApi(buildCommuteConfirmationFixture())
    const moved = { employer: 4, address: 'Thimi, Bhaktapur', latitude: '27.680000', longitude: '85.387000' }
    let refused = 0
    server.use(
      http.post(PATH, () => {
        refused += 1
        current = buildCommuteConfirmationFixture({ workplace: moved })
        return HttpResponse.json(
          { detail: 'Changed.', localization: [{ path: ['detail'], code: 'commute_confirmation_place_changed', params: {} }] },
          { status: 409 },
        )
      }, { once: true }),
    )
    renderWithProviders(<CommuteConfirmationPanel jobId={5} />)
    await userEvent.click(await screen.findByRole('button', { name: CONFIRM }))

    expect(await screen.findByText('Thimi, Bhaktapur')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(en.server.commute_confirmation_place_changed)
    expect(screen.queryByText('Baneshwor, Kathmandu')).not.toBeInTheDocument()
    expect(refused).toBe(1)
    expect(changes).toEqual([])

    await userEvent.click(screen.getByRole('button', { name: CONFIRM }))
    await waitFor(() => expect(changes).toEqual([['POST', { workplace: moved }]]))
  })

  it('cannot confirm an old workplace while the new one fails to load, and can again afterwards', async () => {
    mockApi(buildCommuteConfirmationFixture())
    const moved = { employer: 4, address: 'Thimi, Bhaktapur', latitude: '27.680000', longitude: '85.387000' }
    let isDown = true
    server.use(
      http.post(PATH, () => {
        // From now on the state cannot be read, until `isDown` changes.
        current = buildCommuteConfirmationFixture({ workplace: moved })
        server.use(
          http.get(PATH, () => {
            reads += 1
            return isDown ? new HttpResponse(null, { status: 500 }) : HttpResponse.json(current)
          }),
        )
        return HttpResponse.json(
          { detail: 'Changed.', localization: [{ path: ['detail'], code: 'commute_confirmation_place_changed', params: {} }] },
          { status: 409 },
        )
      }, { once: true }),
    )
    const { container } = renderWithProviders(<CommuteConfirmationPanel jobId={5} />)
    await userEvent.click(await screen.findByRole('button', { name: CONFIRM }))

    const expectUnavailable = () => {
      expect(screen.queryByRole('button', { name: CONFIRM })).not.toBeInTheDocument()
      expect(screen.queryByText('Baneshwor, Kathmandu')).not.toBeInTheDocument()
      expect(screen.getByText(en.commute.confirmation.unavailable)).toBeInTheDocument()
    }
    const retry = await screen.findByRole('button', { name: 'Try again' })
    expectUnavailable()
    expect(screen.getByText(en.server.commute_confirmation_place_changed)).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()

    // The message follows the language, without another request.
    const before = reads
    await act(() => i18next.changeLanguage('ne'))
    expect(screen.getByText(ne.commute.confirmation.unavailable)).toBeInTheDocument()
    await act(() => i18next.changeLanguage('en'))
    expect(reads).toBe(before)

    // A retry that fails changes nothing.
    await userEvent.click(retry)
    await waitFor(() => expect(reads).toBe(before + 1))
    expectUnavailable()

    isDown = false
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Thimi, Bhaktapur')).toBeInTheDocument()
    expect(screen.queryByText(en.commute.confirmation.unavailable)).not.toBeInTheDocument()
    expect(changes).toEqual([])

    await userEvent.click(await screen.findByRole('button', { name: CONFIRM }))
    await waitFor(() => expect(changes).toEqual([['POST', { workplace: moved }]]))
  })

  it('can still be withdrawn when the state cannot be read again', async () => {
    mockApi(buildCommuteConfirmationFixture({ commute: 'confirmed' }))
    server.use(
      http.delete(PATH, () => {
        server.use(http.get(PATH, () => new HttpResponse(null, { status: 500 }), { once: true }))
        return new HttpResponse(null, { status: 503 })
      }, { once: true }),
    )
    renderWithProviders(<CommuteConfirmationPanel jobId={5} />)
    await userEvent.click(await screen.findByRole('button', { name: WITHDRAW }))
    expect(await screen.findByText(en.commute.confirmation.unavailable)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: WITHDRAW }))
    expect(await screen.findByRole('button', { name: CONFIRM })).toBeInTheDocument()
    expect(changes).toEqual([['DELETE', null]])
  })

  it('says that an earlier confirmation has ended', async () => {
    mockApi(buildCommuteConfirmationFixture({
      workplace_changed: true, message_code: { code: 'commute_confirmation_workplace_changed', params: {} },
    }))
    renderWithProviders(<CommuteConfirmationPanel jobId={5} />)
    expect(await screen.findByText(en.server.commute_confirmation_workplace_changed)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: CONFIRM })).toBeInTheDocument()
  })

  it('explains a job that has just closed', async () => {
    mockApi(buildCommuteConfirmationFixture())
    server.use(
      http.post(PATH, () => {
        current = buildCommuteConfirmationFixture({ can_confirm: false, workplace: null })
        return HttpResponse.json(
          { detail: 'Closed.', localization: [{ path: ['detail'], code: 'commute_confirmation_job_closed', params: {} }] },
          { status: 400 },
        )
      }),
    )
    renderWithProviders(<CommuteConfirmationPanel jobId={5} />)
    await userEvent.click(await screen.findByRole('button', { name: CONFIRM }))
    expect(await screen.findByRole('alert')).toHaveTextContent(en.server.commute_confirmation_job_closed)
    await waitFor(() => expect(screen.queryByRole('button', { name: CONFIRM })).not.toBeInTheDocument())
  })

  it('offers nothing for a closed job without a confirmation', async () => {
    mockApi(buildCommuteConfirmationFixture({ can_confirm: false, workplace: null }))
    const { container } = renderWithProviders(<CommuteConfirmationPanel jobId={5} />)
    await waitFor(() => expect(reads).toBe(1))
    expect(container).toBeEmptyDOMElement()
  })

  it.each([['a visitor', null], ['an employer', { ...WORKER, role: 'EMPLOYER' as const }]])(
    'neither asks for nor shows anything to %s', async (_, viewer) => {
      mockApi(buildCommuteConfirmationFixture())
      if (viewer) setAuthenticatedUser(viewer)
      else resetAuthStore()
      const { container } = renderWithProviders(<CommuteConfirmationPanel jobId={5} />)
      await act(() => new Promise((resolve) => setTimeout(resolve, 20)))
      expect(container).toBeEmptyDOMElement()
      expect(reads).toBe(0)
    },
  )

  it('changes language without requests', async () => {
    mockApi(buildCommuteConfirmationFixture())
    renderWithProviders(<CommuteConfirmationPanel jobId={5} />)
    await screen.findByRole('button', { name: CONFIRM })
    await act(() => i18next.changeLanguage('ne'))
    expect(screen.getByRole('button', { name: ne.server.commute_confirm_action })).toBeInTheDocument()
    expect(screen.getByText(ne.server.commute_confirmation_notice)).toBeInTheDocument()
    expect(reads).toBe(1)
  })
})

describe('CommuteConfirmationList', () => {
  it('lists every confirmation, also of closed jobs, with a way to withdraw', async () => {
    mockApi(buildCommuteConfirmationFixture({ commute: 'confirmed', can_confirm: false }))
    server.use(
      http.get(`${API_ROOT}/applications/commute-confirmations/`, () =>
        HttpResponse.json(current.commute === 'confirmed' ? [current] : []),
      ),
    )
    const { container } = renderWithProviders(<CommuteConfirmationList />)
    expect(await screen.findByText('House Wiring for New Apartment Block')).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
    await userEvent.click(screen.getByRole('button', { name: WITHDRAW }))
    await waitFor(() => expect(container).toBeEmptyDOMElement())
    expect(changes).toEqual([['DELETE', null]])
  })
})

describe('what an employer sees of it', () => {
  it.each([
    ['confirmed', en.server.commute_confirmed],
    ['not_confirmed', en.server.commute_not_confirmed],
  ] as const)('is the exact meaning of %s', (commute, text) => {
    setAuthenticatedUser({ ...WORKER, role: 'EMPLOYER' })
    renderWithProviders(<ApplicantCard application={buildApplicationFixture({ commute })} jobId="5" />)
    expect(screen.getByText(text)).toBeInTheDocument()
  })

  it('is nothing if the API does not say', () => {
    setAuthenticatedUser({ ...WORKER, role: 'EMPLOYER' })
    const { container } = renderWithProviders(<ApplicantCard application={buildApplicationFixture()} jobId="5" />)
    expect(container).not.toHaveTextContent(/travel/i)
  })
})
