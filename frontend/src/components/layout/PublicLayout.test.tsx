import '@/i18n'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, within } from '@testing-library/react'
import { createTestQueryClient, resetAuthStore, setAuthenticatedUser } from '@/test/utils'
import { PublicLayout } from './PublicLayout'

const WORKER_USER = {
  id: 1,
  username: 'demo_worker_electrician',
  email: 'electrician@example.com',
  phone_number: '9811100011',
  role: 'WORKER' as const,
  is_contact_verified: true,
}

const EMPLOYER_USER = {
  id: 2,
  username: 'demo_employer_verified',
  email: 'employer@example.com',
  phone_number: '9811100022',
  role: 'EMPLOYER' as const,
  is_contact_verified: true,
}

function renderPublicLayout(route = '/jobs', layout = <PublicLayout />) {
  return render(
    <QueryClientProvider client={createTestQueryClient()}>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route
            element={layout}
          >
            <Route path="/" element={<p>landing-page-content</p>} />
            <Route path="/jobs" element={<p>browse-jobs-content</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('PublicLayout navigation', () => {
  beforeEach(() => resetAuthStore())

  it('shows Log In / Register for an unauthenticated visitor', () => {
    renderPublicLayout()

    expect(screen.getAllByRole('link', { name: /log in/i }).length).toBeGreaterThan(0)
    expect(screen.getAllByRole('link', { name: /register/i }).length).toBeGreaterThan(0)
  })

  it('does not show Log In / Register for an already-authenticated Worker visiting a public route', () => {
    setAuthenticatedUser(WORKER_USER)
    renderPublicLayout()

    expect(screen.queryByRole('link', { name: /log in/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /register/i })).not.toBeInTheDocument()
  })

  it('offers no logout where the route turns the account controls off', () => {
    setAuthenticatedUser(WORKER_USER)
    renderPublicLayout('/jobs', <PublicLayout showAccount={false} />)

    expect(screen.queryByRole('button', { name: 'Profile menu' })).not.toBeInTheDocument()
  })

  it.each(['/', '/jobs', '/jobs/'])('keeps logout for a signed-in user on %s', async (route) => {
    setAuthenticatedUser(WORKER_USER)
    renderPublicLayout(route)
    await userEvent.click(screen.getByRole('button', { name: 'Profile menu' }))

    expect(screen.getByRole('button', { name: /log out/i })).toBeInTheDocument()
  })

  it.each([
    { user: WORKER_USER, home: '/worker' },
    { user: EMPLOYER_USER, home: '/employer' },
  ])('keeps only Home and Browse Jobs in both bars for $home', async ({ user, home }) => {
    setAuthenticatedUser(user)
    renderPublicLayout()
    for (const name of ['Primary', 'Bottom navigation']) {
      const bar = within(screen.getByRole('navigation', { name }))
      expect(bar.getAllByRole('link')).toHaveLength(2)
      expect(bar.getByRole('link', { name: 'Home' })).toHaveAttribute('href', home)
      expect(bar.getByRole('link', { name: 'Browse Jobs' })).toHaveAttribute('href', '/jobs')
    }
    expect(screen.queryByRole('link', { name: 'Profile' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Profile menu' }))
    expect(screen.getByRole('link', { name: 'Profile' })).toHaveAttribute('href', home + '/profile')
    expect(screen.getByText(user.username)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Log out' })).toBeInTheDocument()
  })

  it('keeps Browse Jobs visible in both the authenticated and unauthenticated nav', () => {
    renderPublicLayout()
    expect(screen.getAllByRole('link', { name: /browse jobs/i }).length).toBeGreaterThan(0)

    act(() => setAuthenticatedUser(WORKER_USER))
    expect(screen.getAllByRole('link', { name: /browse jobs/i }).length).toBeGreaterThan(0)
  })

  it('keeps the full-width dashboard header when a worker visits the landing page', async () => {
    setAuthenticatedUser({ ...WORKER_USER, username: 'demo_worker_sita' })
    renderPublicLayout('/')

    expect(screen.getByRole('banner').firstElementChild).toHaveClass('w-full', 'max-w-none')
    await userEvent.click(screen.getByRole('button', { name: 'Profile menu' }))
    expect(screen.getByText(/demo_worker_sita/)).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: /opportunity advisory/i }).length).toBeGreaterThan(0)
  })

  it('uses the marketing header treatment only at the landing page, not on other public routes', () => {
    const { unmount } = renderPublicLayout('/')
    const landingBrowseJobsLinks = screen.getAllByRole('link', { name: /browse jobs/i })
    expect(landingBrowseJobsLinks.some((link) => link.className.includes('rounded-full'))).toBe(true)
    unmount()

    renderPublicLayout('/jobs')
    const jobsBrowseJobsLinks = screen.getAllByRole('link', { name: /browse jobs/i })
    expect(jobsBrowseJobsLinks.some((link) => link.className.includes('rounded-full'))).toBe(false)
  })
})
