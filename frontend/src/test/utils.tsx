import type { ReactElement, ReactNode } from 'react'
import { getConfig, render } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { onTestFinished, vi } from 'vitest'
import { useAuthStore } from '@/state/authStore'
import { API_ROOT } from '@/test/msw/handlers'
import { server } from '@/test/msw/server'
import type { CurrentUser } from '@/types/user'

export function createTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
}

export function resetAuthStore(): void {
  useAuthStore.setState({ accessToken: null, user: null, isBootstrapping: false })
}

export function setAuthenticatedUser(user: CurrentUser, accessToken = 'test-access-token'): void {
  useAuthStore.setState({ accessToken, user, isBootstrapping: false })
}

export function renderWithProviders(
  ui: ReactElement,
  {
    route = '/',
    queryClient = createTestQueryClient(),
  }: { route?: string; queryClient?: QueryClient } = {},
) {
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[route]}>{children}</MemoryRouter>
      </QueryClientProvider>
    )
  }

  return render(ui, { wrapper: Wrapper })
}

/**
 * Watches for the mocked API's next answer to `path` (query string included).
 * Call it inside a test, before the action that causes the request, then await
 * the function it returns. That wait ends with the response, not a time limit,
 * so a slow machine cannot fail it. If no response comes, the test's own timeout
 * applies.
 *
 * When the test ends, however it ends, the listener is removed and a wait that
 * is still open is rejected. Otherwise it would leave React's act() mode off for
 * the next test, and a later response could resume the finished one.
 */
export function watchForResponse(path: string): () => Promise<void> {
  const answered = new Promise<void>((resolve, reject) => {
    const listener = ({ request }: { request: Request }) => {
      if (request.url === `${API_ROOT}${path}`) resolve()
    }
    server.events.on('response:mocked', listener)
    onTestFinished(() => {
      server.events.removeListener('response:mocked', listener)
      reject(new Error(`The test ended before ${path} was answered.`))
    })
  })
  // A test may fail before it starts to wait.
  answered.catch(() => {})

  // Testing Library's own wrapper for waits: React may update the page meanwhile
  // without act() warnings.
  return () => getConfig().asyncWrapper(() => answered)
}

/**
 * jsdom's `window.location.assign` is non-configurable, so `vi.spyOn`
 * can't touch it directly — replace the whole `location` object instead.
 * Used to assert a hard-navigation call (e.g. logout) without jsdom
 * attempting (and failing) a real navigation. Call the returned
 * `restore()` in `afterEach`/at the end of the test.
 */
export function mockWindowLocationAssign(): { assignSpy: ReturnType<typeof vi.fn>; restore: () => void } {
  const original = window.location
  const assignSpy = vi.fn()

  Object.defineProperty(window, 'location', {
    configurable: true,
    value: { ...original, assign: assignSpy },
  })

  return {
    assignSpy,
    restore: () => {
      Object.defineProperty(window, 'location', {
        configurable: true,
        value: original,
      })
    },
  }
}

/** Matches the paragraph, or list item without paragraphs, that has this text,
 * also when a part of it is in its own element, such as a name marked with its
 * language. Other elements are skipped: reading the text of each one is slow. */
export const lineWithText = (pattern: RegExp) => (_: string, element: Element | null) =>
  element !== null &&
  (element.tagName === 'P' || (element.tagName === 'LI' && !element.querySelector('p'))) &&
  pattern.test(element.textContent ?? '')
