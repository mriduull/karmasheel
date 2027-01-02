import '@/i18n'
import { beforeEach, describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { Home } from 'lucide-react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { server } from '@/test/msw/server'
import { API_ROOT } from '@/test/msw/handlers'
import { createTestQueryClient, mockWindowLocationAssign, setAuthenticatedUser } from '@/test/utils'
import { useAuthStore } from '@/state/authStore'
import { tokenStorage } from '@/api/tokenStorage'
import { queryClient as appQueryClient } from '@/lib/queryClient'
import { buildWorkerProfileFixture } from '@/test/fixtures'
import { NavShell } from './NavShell'

const WORKER_USER = {
  id: 1,
  username: 'demo_worker_electrician',
  email: 'electrician@example.com',
  phone_number: '9811100011',
  role: 'WORKER' as const,
  is_contact_verified: true,
}

function renderNavShell() {
  return render(
    <QueryClientProvider client={createTestQueryClient()}>
      <MemoryRouter initialEntries={['/worker']}>
        <Routes>
          <Route
            path="/worker"
            element={
              <NavShell
                items={[{ to: '/worker', label: 'Home', icon: Home }]}
                brandHref="/worker"
                profileItems={[{ to: '/worker/profile', label: 'Profile', icon: Home }]}
              >
                <p>worker-dashboard-content</p>
              </NavShell>
            }
          />
          <Route path="/" element={<p>public-landing-page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('NavShell — presentation variant', () => {
  it('defaults to the "app" header treatment, preserving the same landmark and items', () => {
    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <MemoryRouter initialEntries={['/']}>
          <NavShell items={[{ to: '/jobs', label: 'Browse Jobs', icon: Home }]} brandHref="/">
            <p>content</p>
          </NavShell>
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(screen.getByRole('navigation', { name: 'Primary' })).toBeInTheDocument()
    expect(screen.getByRole('banner').firstElementChild).toHaveClass('w-full', 'max-w-none')
    // Desktop links and mobile bottom tabs are CSS-hidden by breakpoint.
    const browseJobsLinks = screen.getAllByRole('link', { name: 'Browse Jobs' })
    expect(browseJobsLinks.length).toBeGreaterThan(0)
    browseJobsLinks.forEach((link) => expect(link).toHaveAttribute('href', '/jobs'))
    expect(browseJobsLinks.some((link) => link.className.includes('rounded-full'))).toBe(false)
  })

  it('applies the "public" marketing treatment without changing routes, items, or the landmark', () => {
    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <MemoryRouter initialEntries={['/']}>
          <NavShell
            items={[{ to: '/jobs', label: 'Browse Jobs', icon: Home }]}
            brandHref="/"
            variant="public"
          >
            <p>content</p>
          </NavShell>
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(screen.getByRole('navigation', { name: 'Primary' })).toBeInTheDocument()
    expect(screen.getByRole('banner').firstElementChild).toHaveClass('mx-auto', 'max-w-6xl')
    const browseJobsLinks = screen.getAllByRole('link', { name: 'Browse Jobs' })
    expect(browseJobsLinks.length).toBeGreaterThan(0)
    browseJobsLinks.forEach((link) => expect(link).toHaveAttribute('href', '/jobs'))
    // At least the desktop/tablet top-bar instances get the pill
    // treatment — the mobile bottom-tab item is unaffected by variant.
    expect(browseJobsLinks.some((link) => link.className.includes('rounded-full'))).toBe(true)
  })
})

describe('NavShell — current-user display and logout', () => {
  beforeEach(() => {
    tokenStorage.setRefreshToken('a-refresh-token')
  })

  it('shows identity, language and logout only inside the profile menu', async () => {
    setAuthenticatedUser(WORKER_USER)
    renderNavShell()
    const trigger = screen.getByRole('button', { name: 'Profile menu' })
    expect(trigger).toHaveTextContent('DW')
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('group', { name: 'Language' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Log out' })).not.toBeInTheDocument()

    await userEvent.click(trigger)
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText(WORKER_USER.username)).toBeInTheDocument()
    expect(screen.getByText('Worker')).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Language' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Log out' })).toBeInTheDocument()
  })

  it('uses the worker photo and falls back to initials if it fails to load', async () => {
    setAuthenticatedUser({ ...WORKER_USER, display_name: 'Sita Rai' })
    server.use(
      http.get(`${API_ROOT}/profiles/worker/me/`, () =>
        HttpResponse.json(buildWorkerProfileFixture({ profile_photo_url: '/media/sita.jpg' })),
      ),
    )
    renderNavShell()
    const trigger = screen.getByRole('button', { name: 'Profile menu' })
    const photo = await within(trigger).findByRole('presentation')
    expect(photo).toHaveAttribute('src', '/media/sita.jpg')
    fireEvent.error(photo)
    expect(trigger).toHaveTextContent('SR')
  })

  it('supports keyboard navigation, Escape, and outside clicks', async () => {
    setAuthenticatedUser(WORKER_USER)
    renderNavShell()
    const user = userEvent.setup()
    const trigger = screen.getByRole('button', { name: 'Profile menu' })
    trigger.focus()
    await user.keyboard('{Enter}')
    await user.tab()
    expect(screen.getByRole('link', { name: 'Profile' })).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(trigger).toHaveFocus()
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    await user.click(trigger)
    await user.click(screen.getByRole('main'))
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
  })

  it('logs out: calls the backend logout endpoint, clears local auth state and cached data, and requests the public landing page', async () => {
    setAuthenticatedUser(WORKER_USER)
    appQueryClient.setQueryData(['me'], WORKER_USER)

    let loggedOutRefreshToken: unknown = null
    server.use(
      http.post(`${API_ROOT}/auth/logout/`, async ({ request }) => {
        const body = (await request.json()) as { refresh: string }
        loggedOutRefreshToken = body.refresh
        return new HttpResponse(null, { status: 204 })
      }),
    )

    // A hard navigation (`window.location.assign`), not client-side
    // navigate() — see NavShell.tsx's handleLogout for why (a verified
    // race against the currently-mounted route guard's own reactive
    // redirect to /login). jsdom doesn't implement real navigation, so
    // this is asserted via a spy rather than by checking rendered content.
    const { assignSpy, restore } = mockWindowLocationAssign()

    const user = userEvent.setup()
    renderNavShell()

    await user.click(screen.getByRole('button', { name: 'Profile menu' }))
    await user.click(screen.getByRole('button', { name: /log out/i }))

    await waitFor(() => expect(assignSpy).toHaveBeenCalledWith('/'))
    expect(loggedOutRefreshToken).toBe('a-refresh-token')
    expect(useAuthStore.getState().accessToken).toBeNull()
    expect(useAuthStore.getState().user).toBeNull()
    expect(tokenStorage.getRefreshToken()).toBeNull()
    expect(appQueryClient.getQueryData(['me'])).toBeUndefined()

    restore()
  })

  it('handles an already-expired session safely (logout endpoint itself fails)', async () => {
    setAuthenticatedUser(WORKER_USER)

    server.use(
      http.post(`${API_ROOT}/auth/logout/`, () =>
        HttpResponse.json({ detail: 'The refresh token is invalid, expired, or already blacklisted.' }, { status: 400 }),
      ),
    )

    const { assignSpy, restore } = mockWindowLocationAssign()

    const user = userEvent.setup()
    renderNavShell()

    await user.click(screen.getByRole('button', { name: 'Profile menu' }))
    await user.click(screen.getByRole('button', { name: /log out/i }))

    await waitFor(() => expect(assignSpy).toHaveBeenCalledWith('/'))
    expect(useAuthStore.getState().accessToken).toBeNull()
    expect(useAuthStore.getState().user).toBeNull()

    restore()
  })
})
