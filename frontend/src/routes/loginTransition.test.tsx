import { beforeEach, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import '@/i18n'
import { tokenStorage } from '@/api/tokenStorage'
import { routeConfig } from '@/routes/router'
import { useAuthStore } from '@/state/authStore'
import { buildWorkerProfileFixture } from '@/test/fixtures'
import { API_ROOT } from '@/test/msw/handlers'
import { server } from '@/test/msw/server'
import { createTestQueryClient, mockWindowLocationAssign, resetAuthStore } from '@/test/utils'

const account = (role: 'WORKER' | 'EMPLOYER') => ({
  id: 1, username: 'someone', email: '', phone_number: '9811100011', role, is_contact_verified: true,
})

beforeEach(() => {
  resetAuthStore()
  server.use(
    http.post(`${API_ROOT}/auth/login/`, () => HttpResponse.json({ access: 'access', refresh: 'refresh' })),
    http.get(`${API_ROOT}/profiles/worker/me/`, () => HttpResponse.json(buildWorkerProfileFixture())),
    http.get(`${API_ROOT}/applications/`, () => HttpResponse.json([])),
    http.get(`${API_ROOT}/jobs/`, () => HttpResponse.json([])),
    http.get(`${API_ROOT}/jobs/browse/`, () => HttpResponse.json([])),
    http.get(`${API_ROOT}/taxonomy/tree/`, () => HttpResponse.json([])),
    http.get(`${API_ROOT}/taxonomy/categories/`, () => HttpResponse.json([])),
  )
})

/** Every profile button that is added to the page from now on. The records also keep
 * those that are gone again before anybody could look. */
function watchProfileButtons() {
  const shown = new Set<Element>()
  const read = (records: MutationRecord[]) => {
    for (const node of records.flatMap((record) => [...record.addedNodes])) {
      if (!(node instanceof Element)) continue
      for (const button of [node, ...node.querySelectorAll('button')]) {
        if (button.matches('button') && button.getAttribute('aria-label') === 'Profile menu') shown.add(button)
      }
    }
  }
  const observer = new MutationObserver(read)
  observer.observe(document.body, { childList: true, subtree: true })
  return {
    shown,
    stop: () => {
      read(observer.takeRecords())
      observer.disconnect()
    },
  }
}

function renderRoutes(url: string) {
  const router = createMemoryRouter(routeConfig, { initialEntries: [url] })
  render(
    <QueryClientProvider client={createTestQueryClient()}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return router
}

it.each([
  { role: 'WORKER', home: '/worker', from: '/login' },
  { role: 'EMPLOYER', home: '/employer', from: '/login' },
  { role: 'WORKER', home: '/worker', from: '/login/' },
  { role: 'EMPLOYER', home: '/employer', from: '/LOGIN' },
  { role: 'WORKER', home: '/worker', from: '/%6Cogin' },
  { role: 'EMPLOYER', home: '/employer', from: '/%6Cogin' },
] as const)('$role from $from: the first profile button after login stays and works', async ({ role, home, from }) => {
  server.use(http.get(`${API_ROOT}/auth/me/`, () => HttpResponse.json(account(role))))
  const { assignSpy, restore } = mockWindowLocationAssign()
  const user = userEvent.setup()
  const router = renderRoutes(from)
  await user.type(screen.getByLabelText('Phone number or email'), '9811100011')
  await user.type(screen.getByLabelText('Password'), 'some-password')

  const { shown, stop } = watchProfileButtons()
  await user.click(screen.getByRole('button', { name: 'Log In' }))
  await screen.findByRole('heading', { level: 1, name: /welcome/i })
  stop()

  const profile = screen.getByRole('button', { name: 'Profile menu' })
  expect([...shown]).toEqual([profile])
  expect(router.state.location.pathname).toBe(home)

  await user.click(profile)
  await user.click(screen.getByRole('button', { name: 'Log out' }))
  await waitFor(() => expect(assignSpy).toHaveBeenCalledWith('/'))
  restore()
  expect(tokenStorage.getRefreshToken()).toBeNull()
  expect(useAuthStore.getState().user).toBeNull()
})

it.each([
  '/login', '/login/', '/LOGIN', '/%6Cogin',
  '/register', '/register/', '/REGISTER', '/regist%65r/',
])('a user who becomes signed in on %s sees only the profile button of the dashboard', async (url) => {
  const router = renderRoutes(url)
  expect(screen.getByLabelText('Password')).toBeInTheDocument()
  const { shown, stop } = watchProfileButtons()
  act(() => useAuthStore.setState({ accessToken: 'access', user: account('WORKER') }))
  await screen.findByRole('heading', { level: 1, name: /welcome/i })
  stop()

  expect(router.state.location.pathname).toBe('/worker')
  expect([...shown]).toEqual([screen.getByRole('button', { name: 'Profile menu' })])
})

it.each(['/', '/jobs', '/jobs/', '/unauthorized'])('a signed-in user keeps logout on %s', async (url) => {
  useAuthStore.setState({ accessToken: 'access', user: account('WORKER') })
  renderRoutes(url)

  await userEvent.click(screen.getByRole('button', { name: 'Profile menu' }))
  expect(screen.getByRole('button', { name: 'Log out' })).toBeInTheDocument()
})
